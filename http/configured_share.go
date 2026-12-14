package http

import (
	"errors"
	"net/http"
	"path"
	"sort"
	"strings"

	appErrors "github.com/versioneer-tech/package-r/errors"
	"github.com/versioneer-tech/package-r/share"
)

// configuredShare is the safe, read-only view of a configured public share.
// Password hashes and access tokens must not be returned by this endpoint.
type configuredShare struct {
	Hash              string                      `json:"hash"`
	Source            string                      `json:"source"`
	Path              string                      `json:"path"`
	Description       string                      `json:"description,omitempty"`
	Expire            int64                       `json:"expire"`
	Catalog           string                      `json:"catalog,omitempty"`
	AssetMappings     []share.CatalogAssetMapping `json:"assetMappings,omitempty"`
	PasswordProtected bool                        `json:"passwordProtected"`
	URL               string                      `json:"url"`
}

var configuredShareGetsHandler = withUser(func(w http.ResponseWriter, r *http.Request, d *data) (int, error) {
	links, err := d.store.Share.All()
	if errors.Is(err, appErrors.ErrNotExist) {
		return renderJSON(w, r, []configuredShare{})
	}
	if err != nil {
		return http.StatusInternalServerError, err
	}

	ownerScopes := make(map[uint]string)
	resolved := make([]*share.Link, 0, len(links))
	for _, link := range links {
		ownerScope, ok := ownerScopes[link.UserID]
		if !ok {
			owner, err := d.store.Users.Get(d.server.Root, link.UserID)
			if errors.Is(err, appErrors.ErrNotExist) {
				continue
			}
			if err != nil {
				return http.StatusInternalServerError, err
			}
			ownerScope = cleanAccessPath(owner.Scope)
			ownerScopes[link.UserID] = ownerScope
		}
		// Stored paths use the owner's scope; compare them in the server root.
		item := *link
		item.Path = path.Join(ownerScope, cleanAccessPath(link.Path))
		if link.CatalogURL != "" {
			item.CatalogURL = path.Join(ownerScope, cleanAccessPath(link.CatalogURL))
		}
		resolved = append(resolved, &item)
	}
	configured := configuredSharesForUser(resolved, d.server.Root, d.user.Scope, d.Check)
	return renderJSON(w, r, configured)
})

func configuredSharesForUser(links []*share.Link, source, scope string, allowed func(string) bool) []configuredShare {
	scope = cleanAccessPath(scope)
	configured := make([]configuredShare, 0)

	for _, link := range links {
		sharePath := cleanAccessPath(link.Path)
		if !pathAtOrBelow(sharePath, scope) {
			continue
		}

		requestPath := strings.TrimPrefix(sharePath, scope)
		requestPath = cleanAccessPath(requestPath)
		if !allowed(requestPath) {
			continue
		}
		catalog := ""
		if link.CatalogURL != "" {
			catalog = cleanAccessPath(strings.TrimPrefix(link.CatalogURL, scope))
		}

		configured = append(configured, configuredShare{
			Hash:              link.Hash,
			Source:            source,
			Path:              requestPath,
			Description:       link.Description,
			Expire:            link.Expire,
			Catalog:           catalog,
			AssetMappings:     append([]share.CatalogAssetMapping(nil), link.AssetMappings...),
			PasswordProtected: link.PasswordHash != "",
			URL:               path.Join("/share", link.Hash) + "/",
		})
	}

	sort.Slice(configured, func(i, j int) bool {
		return configured[i].Hash < configured[j].Hash
	})
	return configured
}
