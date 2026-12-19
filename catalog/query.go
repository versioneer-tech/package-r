package catalog

import (
	"encoding/json"
	"errors"
	"net/url"
	"path"
	"strings"
	"time"

	"github.com/versioneer-tech/package-r/share"
)

const defaultSTACVersion = "1.1.0"

var (
	ErrItemNotFound       = errors.New("catalog Item not found")
	ErrCollectionNotFound = errors.New("catalog Collection not found")
	ErrAmbiguousItem      = errors.New("catalog Item ID matches more than one Collection")
)

func tryParseJSON(val interface{}) interface{} {
	s, ok := val.(string)
	if !ok || s == "" || (s[0] != '{' && s[0] != '[') {
		return val
	}
	var parsed interface{}
	if err := json.Unmarshal([]byte(s), &parsed); err == nil {
		return parsed
	}
	return val
}

func bboxToPolygon(bbox []float64) map[string]interface{} {
	xmin, ymin, xmax, ymax := bbox[0], bbox[1], bbox[2], bbox[3]
	return map[string]interface{}{
		"type": "Polygon",
		"coordinates": [][][]float64{{
			{xmin, ymin},
			{xmax, ymin},
			{xmax, ymax},
			{xmin, ymax},
			{xmin, ymin},
		}},
	}
}

func isRelativeAssetHref(href string) bool {
	if href == "" || strings.HasPrefix(href, "/") {
		return false
	}
	parsed, err := url.Parse(href)
	return err == nil && !parsed.IsAbs()
}

// AssetMapping maps a nonstandard catalog href prefix to a path inside a share.
type AssetMapping struct {
	From string
	To   string
}

// QueryOptions describes one catalog request.
type QueryOptions struct {
	CatalogURL       string
	RequestPath      string
	AssetsURL        string
	CatalogEndpoint  string
	CollectionID     string
	CollectionFilter string
	ItemID           string
	View             View
	Description      string
	CatalogPath      string
	Limit            int
	Offset           int
	SharePath        string
	AssetMappings    []AssetMapping
	STAC             *share.STACMetadata
}

func relativeAssetPrefix(sharePath, requestPath string) string {
	cleanSharePath := path.Clean("/" + strings.TrimPrefix(sharePath, "/"))
	cleanRequestPath := path.Clean("/" + strings.TrimPrefix(requestPath, "/"))
	if cleanRequestPath == "/" {
		return ""
	}

	if cleanSharePath == "/" {
		return strings.TrimPrefix(cleanRequestPath, "/")
	}

	if cleanRequestPath == cleanSharePath {
		return ""
	}
	if strings.HasPrefix(cleanRequestPath, cleanSharePath+"/") {
		return strings.TrimPrefix(cleanRequestPath, cleanSharePath+"/")
	}

	shareEntryPath := "/" + path.Base(cleanSharePath)
	if cleanRequestPath == shareEntryPath {
		return ""
	}
	if strings.HasPrefix(cleanRequestPath, shareEntryPath+"/") {
		return strings.TrimPrefix(cleanRequestPath, shareEntryPath+"/")
	}

	return strings.TrimPrefix(cleanRequestPath, "/")
}

func cleanRelativeAssetPath(value string) (string, bool) {
	if strings.HasPrefix(value, "/") || strings.ContainsRune(value, '\x00') {
		return "", false
	}
	clean := path.Clean(value)
	if clean == "." {
		return "", true
	}
	if clean == ".." || strings.HasPrefix(clean, "../") {
		return "", false
	}
	return clean, true
}

func pathInShare(candidate, sharePath string, allowEmbeddedSharePath bool) (string, bool) {
	cleanCandidate := path.Clean("/" + strings.TrimPrefix(candidate, "/"))
	cleanShare := path.Clean("/" + strings.TrimPrefix(sharePath, "/"))
	if cleanShare == "/" {
		return strings.TrimPrefix(cleanCandidate, "/"), true
	}

	prefix := strings.TrimRight(cleanShare, "/") + "/"
	if strings.HasPrefix(cleanCandidate, prefix) {
		return strings.TrimPrefix(cleanCandidate, prefix), true
	}
	if allowEmbeddedSharePath {
		if index := strings.Index(cleanCandidate, prefix); index >= 0 {
			return strings.TrimPrefix(cleanCandidate[index:], prefix), true
		}
	}
	return "", false
}

func absoluteAssetPathInShare(href, sharePath string) (string, bool) {
	parsed, err := url.Parse(href)
	if err != nil || parsed.Host == "" {
		return "", false
	}

	var candidates []string
	switch strings.ToLower(parsed.Scheme) {
	case "http", "https":
		if path.Clean("/"+strings.TrimPrefix(sharePath, "/")) == "/" {
			return "", false
		}
		candidates = []string{parsed.Path}
	case "s3":
		candidates = []string{"/" + parsed.Host + parsed.Path, parsed.Path}
	default:
		return "", false
	}

	for _, candidate := range candidates {
		if relative, ok := pathInShare(candidate, sharePath, true); ok {
			return relative, true
		}
	}
	return "", false
}

func mappedAssetPath(href string, mappings []AssetMapping) (string, bool) {
	for _, mapping := range mappings {
		if mapping.From == "" || !strings.HasPrefix(href, mapping.From) {
			continue
		}
		suffix := strings.TrimLeft(strings.TrimPrefix(href, mapping.From), "/")
		if before, _, found := strings.Cut(suffix, "?"); found {
			suffix = before
		}
		if before, _, found := strings.Cut(suffix, "#"); found {
			suffix = before
		}
		suffix, err := url.PathUnescape(suffix)
		if err != nil {
			return "", false
		}
		return cleanRelativeAssetPath(path.Join(mapping.To, suffix))
	}
	return "", false
}

func assetPathInShare(href, sharePath string, mappings []AssetMapping) (string, bool) {
	if relative, ok := mappedAssetPath(href, mappings); ok {
		return relative, true
	}
	if isRelativeAssetHref(href) {
		parsed, _ := url.Parse(href)
		return cleanRelativeAssetPath(parsed.Path)
	}
	if strings.HasPrefix(href, "/") && !strings.HasPrefix(href, "//") {
		parsed, err := url.Parse(href)
		if err != nil {
			return "", false
		}
		return pathInShare(parsed.Path, sharePath, true)
	}
	return absoluteAssetPathInShare(href, sharePath)
}

func rewriteAssetHrefs(entry map[string]interface{}, assetsURL, sharePath string, mappings []AssetMapping) {
	assetsRaw, ok := entry["assets"]
	if !ok {
		return
	}
	assets, ok := assetsRaw.(map[string]interface{})
	if !ok {
		return
	}

	for _, v := range assets {
		asset, ok := v.(map[string]interface{})
		if !ok {
			continue
		}
		href, ok := asset["href"].(string)
		if !ok {
			continue
		}

		relativePath, internal := assetPathInShare(href, sharePath, mappings)
		if !internal || relativePath == "" {
			continue
		}

		newHref := appendURLPath(assetsURL, relativePath) + "?presign&followRedirect"
		asset["href"] = newHref
	}
}

func hasMatchingAsset(entry map[string]interface{}, sharePath, relativePrefix string, mappings []AssetMapping) bool {
	assetsRaw, ok := entry["assets"]
	if !ok {
		return false
	}
	assets, ok := assetsRaw.(map[string]interface{})
	if !ok {
		return false
	}

	for _, v := range assets {
		asset, ok := v.(map[string]interface{})
		if !ok {
			continue
		}
		href, ok := asset["href"].(string)
		if !ok {
			continue
		}
		if relativePrefix == "" {
			return true
		}
		relativePath, internal := assetPathInShare(href, sharePath, mappings)
		if internal && (relativePath == relativePrefix || strings.HasPrefix(relativePath, strings.TrimRight(relativePrefix, "/")+"/")) {
			return true
		}
	}
	return false
}

func normalizeItemProperties(entry map[string]interface{}) error {
	properties, ok := entry["properties"].(map[string]interface{})
	if !ok {
		properties = map[string]interface{}{}
		entry["properties"] = properties
	}

	itemFields := map[string]bool{
		"type":            true,
		"stac_version":    true,
		"stac_extensions": true,
		"id":              true,
		"geometry":        true,
		"bbox":            true,
		"properties":      true,
		"links":           true,
		"assets":          true,
		"href":            true,
	}
	for key, value := range entry {
		if itemFields[key] {
			continue
		}
		if _, exists := properties[key]; !exists {
			properties[key] = value
		}
		delete(entry, key)
	}

	if properties["datetime"] == nil && properties["start_datetime"] == nil && properties["end_datetime"] == nil {
		if created := properties["created"]; created != nil {
			properties["datetime"] = created
		}
	}
	if properties["datetime"] != nil {
		if _, ok := catalogTime(properties["datetime"]); !ok {
			return errors.New("catalog Item datetime must be an RFC 3339 timestamp")
		}
		return nil
	}
	start, startOK := catalogTime(properties["start_datetime"])
	end, endOK := catalogTime(properties["end_datetime"])
	if !startOK || !endOK || end.Before(start) {
		return errors.New("catalog Item needs datetime or an ordered start_datetime and end_datetime range")
	}
	properties["datetime"] = nil
	return nil
}

func appendURLPath(base, objectPath string) string {
	parts := strings.Split(objectPath, "/")
	for index := range parts {
		parts[index] = url.PathEscape(parts[index])
	}
	return strings.TrimRight(base, "/") + "/" + strings.Join(parts, "/")
}

func addItemLinks(entry map[string]interface{}, collectionID, collectionURL string, metadata *share.STACMetadata) {
	sourceLinks := itemLinks(entry)
	id, _ := entry["id"].(string)
	links := []map[string]interface{}{
		catalogLink("self", catalogSegment(collectionURL+"/items", id), "application/geo+json", metadata),
		catalogLink("collection", collectionURL, "application/json", metadata),
	}
	entry["collection"] = collectionID
	for _, link := range sourceLinks {
		if link["rel"] == "license" {
			links = append(links, link)
		}
	}
	entry["links"] = links
}

func collectionItems(result map[string]interface{}) []map[string]interface{} {
	if result["type"] == "Feature" {
		return []map[string]interface{}{result}
	}
	items, _ := result["features"].([]map[string]interface{})
	if items != nil {
		return items
	}
	rawItems, _ := result["features"].([]interface{})
	items = make([]map[string]interface{}, 0, len(rawItems))
	for _, raw := range rawItems {
		if item, ok := raw.(map[string]interface{}); ok {
			items = append(items, item)
		}
	}
	return items
}

func itemLinks(item map[string]interface{}) []map[string]interface{} {
	links, _ := item["links"].([]map[string]interface{})
	if links != nil {
		return links
	}
	rawLinks, _ := item["links"].([]interface{})
	links = make([]map[string]interface{}, 0, len(rawLinks))
	for _, raw := range rawLinks {
		if link, ok := raw.(map[string]interface{}); ok {
			links = append(links, link)
		}
	}
	return links
}

func collectionSTACVersion(result map[string]interface{}, items []map[string]interface{}) string {
	if version, ok := result["stac_version"].(string); ok && version != "" {
		return version
	}
	for _, item := range items {
		if version, ok := item["stac_version"].(string); ok && version != "" {
			return version
		}
	}
	return defaultSTACVersion
}

func catalogTime(value interface{}) (time.Time, bool) {
	switch typed := value.(type) {
	case time.Time:
		return typed, true
	case string:
		parsed, err := time.Parse(time.RFC3339Nano, typed)
		return parsed, err == nil
	default:
		return time.Time{}, false
	}
}

func numericBBox(value interface{}) ([]float64, bool) {
	if fields, ok := value.(map[string]interface{}); ok {
		bbox := make([]float64, 4)
		for i, key := range []string{"xmin", "ymin", "xmax", "ymax"} {
			coordinate, ok := fields[key].(float64)
			if !ok {
				return nil, false
			}
			bbox[i] = coordinate
		}
		return bbox, true
	}
	if bbox, ok := value.([]float64); ok && len(bbox) == 4 {
		return append([]float64(nil), bbox...), true
	}
	raw, ok := value.([]interface{})
	if !ok || len(raw) != 4 {
		return nil, false
	}
	bbox := make([]float64, 4)
	for index, coordinate := range raw {
		number, ok := coordinate.(float64)
		if !ok {
			return nil, false
		}
		bbox[index] = number
	}
	return bbox, true
}

func normalizeCatalogItem(entry map[string]interface{}, options *QueryOptions) error {
	if _, ok := entry["type"]; !ok {
		entry["type"] = "Feature"
	}
	if _, ok := entry["stac_version"]; !ok {
		entry["stac_version"] = defaultSTACVersion
	}

	if bbox, ok := numericBBox(entry["bbox"]); ok {
		entry["bbox"] = bbox
	}

	if geomStr, ok := entry["geometry"].(string); ok && (geomStr != "" && geomStr[0] == '{') {
		var geomObj map[string]interface{}
		if err := json.Unmarshal([]byte(geomStr), &geomObj); err == nil {
			entry["geometry"] = geomObj
		}
	}

	geom, hasGeom := entry["geometry"].(map[string]interface{})
	if !hasGeom || len(geom) == 0 {
		if bbox, ok := numericBBox(entry["bbox"]); ok {
			entry["geometry"] = bboxToPolygon(bbox)
		} else {
			entry["geometry"] = nil
		}
	}

	if err := normalizeItemProperties(entry); err != nil {
		return err
	}
	addItemSTACMetadata(entry, options.STAC, options.AssetMappings)

	if repo, ok := entry["repository"]; ok {
		if props, ok := entry["properties"].(map[string]interface{}); ok {
			props["repository"] = repo
		}
		delete(entry, "repository")
	}

	delete(entry, "href")

	rewriteAssetHrefs(entry, options.AssetsURL, options.SharePath, options.AssetMappings)
	addHTTPItemRefs(entry, options.AssetsURL, options.STAC)
	return nil
}

func redactCatalogURL(message, catalogURL string) string {
	if catalogURL == "" {
		return message
	}
	return strings.ReplaceAll(message, catalogURL, "[signed catalog URL]")
}
