package catalog

import (
	"errors"
	"maps"
	"net/url"
	"slices"
	"strconv"
	"strings"

	"github.com/versioneer-tech/package-r/share"
)

// View selects the response shape for a catalog request.
type View int

const (
	AssetPath View = iota
	Root
	Collections
	Collection
	Items
)

type catalogItem struct {
	id         string
	collection string
	entry      map[string]interface{}
}

type publication struct {
	options     *QueryOptions
	base        string
	ids         []string
	fallbackID  string
	collections map[string]*collectionSummary
}

func catalogLink(rel, href, mediaType string, metadata *share.STACMetadata) map[string]interface{} {
	link := map[string]interface{}{"rel": rel, "href": href, "type": mediaType}
	addHTTPLinkRef(link, metadata)
	return link
}

func catalogSegment(base, id string) string {
	// Browsers remove dot segments when resolving URLs.
	if id == "." || id == ".." || strings.HasPrefix(id, "~") {
		id = "~" + id
	}
	return base + "/" + url.PathEscape(id)
}

// IDFromSegment decodes a catalog identifier after URL path unescaping.
func IDFromSegment(segment string) string {
	if segment == "~." || segment == "~.." || strings.HasPrefix(segment, "~~") {
		return segment[1:]
	}
	return segment
}

func assignUnassignedCollection(shareID string, sourceCollections map[string]bool) string {
	fallbackID := shareID
	unassigned := sourceCollections[""]
	if unassigned && sourceCollections[fallbackID] && fallbackID != "" {
		fallbackID += "-unassigned"
		for i := 2; sourceCollections[fallbackID]; i++ {
			fallbackID = shareID + "-unassigned-" + strconv.Itoa(i)
		}
	}
	delete(sourceCollections, "")
	if unassigned || len(sourceCollections) == 0 {
		sourceCollections[fallbackID] = true
	}
	return fallbackID
}

func (p *publication) collectionURL(id string) string {
	if len(p.ids) > 1 {
		return catalogSegment(p.base+"/collections", id)
	}
	return p.base
}

func (p *publication) collectionID(source string) string {
	if source == "" {
		return p.fallbackID
	}
	return source
}

func (p *publication) linkItems(items []catalogItem) ([]map[string]interface{}, error) {
	features := make([]map[string]interface{}, 0, len(items))
	seen := make(map[[2]string]bool, len(items))
	for _, item := range items {
		id := p.collectionID(item.collection)
		if p.options.CollectionFilter != "" && id != p.options.CollectionFilter {
			continue
		}
		key := [2]string{id, item.id}
		if seen[key] {
			return nil, errors.New("catalog Item IDs must be unique within each Collection")
		}
		seen[key] = true
		addItemLinks(item.entry, id, p.collectionURL(id), p.options.STAC)
		features = append(features, item.entry)
	}

	return features, nil
}

func newPublication(options *QueryOptions, sourceCollections map[string]bool) (*publication, error) {
	fallbackID := assignUnassignedCollection(options.CollectionID, sourceCollections)
	if options.CollectionFilter != "" && (len(sourceCollections) == 1 || !sourceCollections[options.CollectionFilter]) {
		return nil, ErrCollectionNotFound
	}
	return &publication{
		options:     options,
		base:        strings.TrimRight(options.CatalogEndpoint, "/"),
		ids:         slices.Sorted(maps.Keys(sourceCollections)),
		fallbackID:  fallbackID,
		collections: make(map[string]*collectionSummary, len(sourceCollections)),
	}, nil
}

func (p *publication) itemResponse(relativePrefix string, items []catalogItem, matched int64) (map[string]interface{}, error) {
	features, err := p.linkItems(items)
	if err != nil {
		return nil, err
	}
	if p.options.ItemID != "" {
		switch len(features) {
		case 0:
			return nil, ErrItemNotFound
		case 1:
			return features[0], nil
		default:
			return nil, ErrAmbiguousItem
		}
	}
	if p.options.View == Items {
		return itemsPage(p.options, p.collectionURL(p.options.CollectionFilter), features, matched), nil
	}
	if len(features) == 1 {
		return features[0], nil
	}
	return assetPathItems(p.options, p.base, relativePrefix, features), nil
}

func (p *publication) collection(id string) map[string]interface{} {
	options := p.options
	href := p.collectionURL(id)
	catalogPath := options.CatalogPath
	description := options.Description
	if len(p.ids) > 1 {
		catalogPath = ""
		if description == "" {
			description = "STAC Collection for " + id + " in the " + options.CollectionID + " share."
		}
	}
	summary := p.collections[id]
	if summary == nil {
		summary = &collectionSummary{}
	}
	collection := summary.document(id, href, description, options.STAC, options.AssetsURL, catalogPath)
	links := itemLinks(collection)
	if len(p.ids) > 1 {
		collection["title"] = id
		links = append(links, catalogLink("root", p.base, "application/json", options.STAC),
			catalogLink("parent", p.base, "application/json", options.STAC))
	}
	collection["links"] = append(links, catalogLink("items", href+"/items", "application/geo+json", options.STAC))
	return collection
}

func (p *publication) collectionResponse() (map[string]interface{}, error) {
	options := p.options
	switch options.View {
	case Root:
		if len(p.ids) == 1 {
			return p.collection(p.ids[0]), nil
		}
		return p.root(), nil
	case Collections:
		if len(p.ids) == 1 {
			return nil, ErrCollectionNotFound
		}
		collections := make([]map[string]interface{}, 0, len(p.ids))
		for _, id := range p.ids {
			collections = append(collections, p.collection(id))
		}
		return map[string]interface{}{
			"collections": collections,
			"links": []map[string]interface{}{
				catalogLink("self", p.base+"/collections", "application/json", options.STAC),
				catalogLink("root", p.base, "application/json", options.STAC),
			},
		}, nil
	case Collection:
		return p.collection(options.CollectionFilter), nil
	case Items, AssetPath:
		return nil, errors.New("catalog view does not return a Collection")
	}
	return nil, errors.New("unknown catalog view")
}

func (p *publication) root() map[string]interface{} {
	options, base := p.options, p.base
	links := make([]map[string]interface{}, 0, 3+len(p.ids))
	links = append(links,
		catalogLink("self", base, "application/json", options.STAC),
		catalogLink("root", base, "application/json", options.STAC),
		catalogLink("data", base+"/collections", "application/json", options.STAC),
	)
	for _, id := range p.ids {
		link := catalogLink("child", p.collectionURL(id), "application/json", options.STAC)
		link["title"] = id
		links = append(links, link)
	}
	description := options.Description
	if description == "" {
		description = "STAC catalog for the " + options.CollectionID + " share."
	}
	root := map[string]interface{}{
		"type": "Catalog", "stac_version": defaultSTACVersion, "id": options.CollectionID,
		"description": description, "links": links,
	}
	if options.STAC != nil && options.STAC.Title != "" {
		root["title"] = options.STAC.Title
	}
	if options.STAC != nil && options.STAC.HTTPAuth != nil {
		schemes := map[string]interface{}{}
		root["auth:schemes"] = schemes
		addHTTPAuthSchemes(root, schemes, options.STAC)
	}
	return root
}

func itemsPage(options *QueryOptions, collectionURL string, features []map[string]interface{}, matched int64) map[string]interface{} {
	base := collectionURL + "/items"
	pageURL := func(offset int) string {
		query := url.Values{"limit": {strconv.Itoa(options.Limit)}}
		if offset > 0 {
			query.Set("offset", strconv.Itoa(offset))
		}
		return base + "?" + query.Encode()
	}
	links := []map[string]interface{}{
		catalogLink("self", pageURL(options.Offset), "application/geo+json", options.STAC),
		catalogLink("collection", collectionURL, "application/json", options.STAC),
	}
	if int64(options.Offset) < matched-int64(len(features)) {
		links = append(links, catalogLink("next", pageURL(options.Offset+len(features)), "application/geo+json", options.STAC))
	}
	return map[string]interface{}{
		"type": "FeatureCollection", "stac_version": collectionSTACVersion(nil, features),
		"features": features, "links": links,
		"numberMatched": matched, "numberReturned": len(features),
	}
}

func assetPathItems(options *QueryOptions, base, relativePrefix string, features []map[string]interface{}) map[string]interface{} {
	if relativePrefix != "" {
		base = appendURLPath(base, relativePrefix)
		if strings.HasSuffix(options.RequestPath, "/") {
			base += "/"
		}
	}
	return map[string]interface{}{
		"type": "FeatureCollection", "stac_version": collectionSTACVersion(nil, features), "features": features,
		"links": []map[string]interface{}{catalogLink("self", base, "application/geo+json", options.STAC)},
	}
}
