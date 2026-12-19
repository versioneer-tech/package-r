package http

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"path"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/spf13/afero"

	"github.com/versioneer-tech/package-r/catalog"
	"github.com/versioneer-tech/package-r/users"
)

const (
	maxRemoteCatalogSize int64 = 256 << 20
	catalogLinkLifetime        = 15 * time.Minute
)

var catalogQuerySlots = make(chan struct{}, 4)

func catalogHandler(w http.ResponseWriter, r *http.Request, d *data) (int, error) {
	shareID, filePath := splitSharePath(r)
	options := catalog.QueryOptions{CollectionID: shareID}
	parts := strings.SplitN(r.URL.EscapedPath(), "/", 2)
	if len(parts) == 1 || parts[1] == "" {
		options.View = catalog.Root
	} else {
		options.View, options.CollectionFilter, options.ItemID = catalogRoute(parts[1])
	}
	if options.View != catalog.AssetPath {
		filePath = "/"
	}
	return serveShareFile(w, r, d, shareID, filePath, func(w http.ResponseWriter, r *http.Request, d *data) (int, error) {
		query := r.URL.Query()
		if query.Has("item") {
			if options.ItemID != "" || query.Get("item") == "" ||
				(options.View != catalog.Root && options.View != catalog.AssetPath) {
				return http.StatusBadRequest, nil
			}
			options.ItemID = query.Get("item")
		}
		if options.View == catalog.Items && options.ItemID == "" && !catalogPage(query, &options) {
			return http.StatusBadRequest, nil
		}
		return serveCatalog(w, r, d, &options)
	})
}

func catalogRoute(escapedPath string) (view catalog.View, collectionID, itemID string) {
	parts := strings.Split(escapedPath, "/")
	for i, part := range parts {
		decoded, err := url.PathUnescape(part)
		if err != nil || decoded == "" {
			return catalog.AssetPath, "", ""
		}
		parts[i] = decoded
	}
	switch parts[0] {
	case "items":
		if len(parts) == 1 {
			return catalog.Items, "", ""
		}
		if len(parts) == 2 {
			return catalog.Items, "", catalog.IDFromSegment(parts[1])
		}
	case "collections":
		if len(parts) == 1 {
			return catalog.Collections, "", ""
		}
		if len(parts) == 2 {
			return catalog.Collection, catalog.IDFromSegment(parts[1]), ""
		}
		if parts[2] == "items" {
			switch len(parts) {
			case 3:
				return catalog.Items, catalog.IDFromSegment(parts[1]), ""
			case 4:
				return catalog.Items, catalog.IDFromSegment(parts[1]), catalog.IDFromSegment(parts[3])
			}
		}
	}
	return catalog.AssetPath, "", ""
}

func catalogPage(query url.Values, options *catalog.QueryOptions) bool {
	options.Limit = 100
	if query.Has("limit") {
		limit, err := strconv.Atoi(query.Get("limit"))
		if err != nil || limit <= 0 {
			return false
		}
		options.Limit = min(limit, 1000)
	}
	if query.Has("offset") {
		offset, err := strconv.Atoi(query.Get("offset"))
		if err != nil || offset < 0 {
			return false
		}
		options.Offset = offset
	}
	return true
}

func serveCatalog(w http.ResponseWriter, r *http.Request, d *data, options *catalog.QueryOptions) (int, error) {
	cf := d.raw.(*catalogedFile)
	if cf.CatalogURL == "" {
		return http.StatusNotFound, nil
	}
	catalogPath, err := catalogPathInShare(cf.CatalogURL, cf.SharePath)
	if err != nil {
		return http.StatusInternalServerError, err
	}
	catalogURL, release, err := remoteCatalogURL(
		r.Context(),
		d.store.Users,
		d.user,
		d.user.Fs,
		cf.SharePath,
		catalogPath,
		cf.ShareExpire,
	)
	if err != nil {
		return http.StatusInternalServerError, err
	}
	defer release()

	options.CatalogURL = catalogURL
	options.RequestPath = cf.File.Path
	options.AssetsURL = localRequestURL(r, d.server.BaseURL, "/api/public/share/"+cf.ShareHash)
	options.CatalogEndpoint = localRequestURL(r, d.server.BaseURL, "/api/public/catalog/"+cf.ShareHash)
	options.CatalogPath = catalogPath
	options.Description = cf.ShareDescription
	options.SharePath = cf.SharePath
	options.STAC = cf.STAC
	options.AssetMappings = make([]catalog.AssetMapping, 0, len(cf.AssetMappings))
	for _, mapping := range cf.AssetMappings {
		options.AssetMappings = append(options.AssetMappings, catalog.AssetMapping{From: mapping.From, To: mapping.To})
	}
	result, err := catalog.QueryCatalogParquet(r.Context(), options)
	if err != nil {
		switch {
		case errors.Is(err, catalog.ErrItemNotFound), errors.Is(err, catalog.ErrCollectionNotFound):
			return http.StatusNotFound, nil
		case errors.Is(err, catalog.ErrAmbiguousItem):
			return http.StatusConflict, nil
		default:
			return http.StatusInternalServerError, err
		}
	}

	if options.ItemID == "" && (options.View == catalog.Root || options.View == catalog.Collections || options.View == catalog.Collection) {
		return renderJSONWithContentType(w, result, "application/json; charset=utf-8")
	}

	return renderJSONWithContentType(w, result, "application/geo+json; charset=utf-8")
}

func catalogPathInShare(catalogURL, sharePath string) (string, error) {
	if relative, ok := pathRelativeToShare(filepath.ToSlash(catalogURL), sharePath); ok {
		return relative, nil
	}
	return "", errors.New("catalog path is outside the shared tree")
}

func pathRelativeToShare(catalogPath, sharePath string) (string, bool) {
	cleanCatalog := path.Clean("/" + strings.TrimPrefix(catalogPath, "/"))
	cleanShare := path.Clean("/" + strings.TrimPrefix(filepath.ToSlash(sharePath), "/"))
	prefix := strings.TrimSuffix(cleanShare, "/") + "/"
	if !strings.HasPrefix(cleanCatalog, prefix) {
		return "", false
	}

	relative := strings.TrimPrefix(cleanCatalog, prefix)
	return relative, relative != "" && relative != "."
}

func remoteCatalogURL(
	ctx context.Context,
	store users.Store,
	user *users.User,
	fsys afero.Fs,
	sharePath string,
	catalogPath string,
	shareExpire int64,
) (remoteURL string, cleanup func(), queryErr error) {
	select {
	case catalogQuerySlots <- struct{}{}:
	case <-ctx.Done():
		return "", nil, ctx.Err()
	}
	var releaseOnce sync.Once
	release := func() {
		releaseOnce.Do(func() { <-catalogQuerySlots })
	}

	info, err := fsys.Stat(catalogPath)
	if err != nil {
		release()
		return "", nil, fmt.Errorf("stat catalog through storage: %w", err)
	}
	if info.Size() < 0 || info.Size() > maxRemoteCatalogSize {
		release()
		return "", nil, fmt.Errorf("catalog exceeds the %d-byte remote query limit", maxRemoteCatalogSize)
	}

	linker, ok := store.(users.PublicLinker)
	if !ok {
		release()
		return "", nil, errors.New("catalog storage does not support signed read URLs")
	}
	lifetime := catalogLinkLifetime
	if shareExpire != 0 {
		remaining := time.Until(time.Unix(shareExpire, 0))
		if remaining <= 0 {
			release()
			return "", nil, errors.New("catalog share has expired")
		}
		if remaining < lifetime {
			lifetime = remaining
		}
	}
	objectPath := slashClean(path.Join(sharePath, catalogPath))
	catalogURL, err := linker.PublicLink(ctx, user, objectPath, lifetime)
	if err != nil {
		release()
		return "", nil, fmt.Errorf("create signed catalog URL: %w", err)
	}
	return catalogURL, release, nil
}
