package catalog

import (
	"net/url"
	"strings"

	"github.com/versioneer-tech/package-r/share"
)

const (
	authExtensionURL      = "https://stac-extensions.github.io/authentication/v1.2.0/schema.json"
	storageExtensionURL   = "https://stac-extensions.github.io/storage/v2.0.0/schema.json"
	alternateExtensionURL = "https://stac-extensions.github.io/alternate-assets/v1.2.0/schema.json"
)

func addExtension(entry map[string]interface{}, extension string) {
	var extensions []interface{}
	switch existing := entry["stac_extensions"].(type) {
	case []interface{}:
		extensions = existing
	case []string:
		for _, value := range existing {
			extensions = append(extensions, value)
		}
	}
	for _, value := range extensions {
		if value == extension {
			return
		}
	}
	entry["stac_extensions"] = append(extensions, extension)
}

func authDescription(auth *share.STACAuth) string {
	parts := []string{"Issuer: " + auth.IssuerURL, "Audience: " + auth.Audience}
	if auth.DiscoveryURL != "" {
		parts = append(parts, "Discovery: "+auth.DiscoveryURL)
	}
	if len(auth.RequiredScopes) != 0 {
		parts = append(parts, "Required scopes: "+strings.Join(auth.RequiredScopes, ", "))
	}
	if len(auth.LoginScopes) != 0 {
		parts = append(parts, "Login scopes: "+strings.Join(auth.LoginScopes, ", "))
	}
	if len(auth.RequiredRoles) != 0 {
		parts = append(parts, "Required roles: "+strings.Join(auth.RequiredRoles, ", "))
	}
	return strings.Join(parts, "; ") + "."
}

func addAuthScheme(entry, schemes map[string]interface{}, name string, scheme map[string]interface{}) {
	schemes[name] = scheme
	addExtension(entry, authExtensionURL)
}

func s3StorageScheme(metadata *share.STACS3) map[string]interface{} {
	scheme := map[string]interface{}{
		"type": "custom-s3", "platform": metadata.EndpointURL, "bucket": metadata.Bucket,
	}
	if metadata.Region != "" {
		scheme["region"] = metadata.Region
	}
	return scheme
}

func s3AuthScheme(metadata *share.STACS3) map[string]interface{} {
	description := "S3 session token. " + authDescription(metadata.Auth)
	if metadata.SigningID != "" {
		description += " Set the access key ID and secret access key to " + metadata.SigningID + "; use the OAuth access token as the AWS session token."
	}
	return map[string]interface{}{"type": "s3", "description": description}
}

func s3Alternate(path string, metadata *share.STACS3) map[string]interface{} {
	location := (&url.URL{Scheme: "s3", Host: metadata.Bucket, Path: "/" + path}).String()
	asset := map[string]interface{}{"href": location, "storage:refs": []string{"s3-export"}}
	if metadata.Auth != nil {
		asset["auth:refs"] = []string{"s3-export"}
	}
	return asset
}

func addItemSTACMetadata(entry map[string]interface{}, metadata *share.STACMetadata, mappings []AssetMapping) {
	if metadata == nil {
		return
	}
	properties, _ := entry["properties"].(map[string]interface{})
	if properties == nil {
		return
	}
	if metadata.HTTPAuth != nil {
		schemes, _ := properties["auth:schemes"].(map[string]interface{})
		if schemes == nil {
			schemes = map[string]interface{}{}
			properties["auth:schemes"] = schemes
		}
		addAuthScheme(entry, schemes, "oauth2-token", map[string]interface{}{
			"type": "http", "scheme": "bearer", "description": authDescription(metadata.HTTPAuth),
		})
	}
	if metadata.S3 != nil {
		addItemS3Metadata(entry, properties, metadata.S3, mappings)
	}
}

func addItemS3Metadata(entry, properties map[string]interface{}, s3 *share.STACS3, mappings []AssetMapping) {
	if s3.Auth != nil {
		schemes, _ := properties["auth:schemes"].(map[string]interface{})
		if schemes == nil {
			schemes = map[string]interface{}{}
			properties["auth:schemes"] = schemes
		}
		addAuthScheme(entry, schemes, "s3-export", s3AuthScheme(s3))
	}
	storage, _ := properties["storage:schemes"].(map[string]interface{})
	if storage == nil {
		storage = map[string]interface{}{}
		properties["storage:schemes"] = storage
	}
	storage["s3-export"] = s3StorageScheme(s3)
	addExtension(entry, storageExtensionURL)
	assets, _ := entry["assets"].(map[string]interface{})
	for _, raw := range assets {
		asset, ok := raw.(map[string]interface{})
		if !ok {
			continue
		}
		href, _ := asset["href"].(string)
		path, ok := relativeS3Path(href, mappings)
		if !ok {
			continue
		}
		alternate, _ := asset["alternate"].(map[string]interface{})
		if alternate == nil {
			alternate = map[string]interface{}{}
			asset["alternate"] = alternate
		}
		if _, exists := alternate["s3"]; exists {
			continue
		}
		alternate["s3"] = s3Alternate(path, s3)
		addExtension(entry, alternateExtensionURL)
	}
}

func relativeS3Path(href string, mappings []AssetMapping) (string, bool) {
	if !isRelativeAssetHref(href) {
		return "", false
	}
	path, ok := assetPathInShare(href, "/", mappings)
	return path, ok && path != ""
}

func addHTTPItemRefs(entry map[string]interface{}, assetsURL string, metadata *share.STACMetadata) {
	if metadata == nil || metadata.HTTPAuth == nil {
		return
	}
	assets, _ := entry["assets"].(map[string]interface{})
	prefix := strings.TrimRight(assetsURL, "/") + "/"
	for _, raw := range assets {
		asset, ok := raw.(map[string]interface{})
		if !ok {
			continue
		}
		href, _ := asset["href"].(string)
		if strings.HasPrefix(href, prefix) {
			asset["auth:refs"] = []string{"oauth2-token"}
		}
	}
}

func addHTTPLinkRef(link map[string]interface{}, metadata *share.STACMetadata) {
	if metadata != nil && metadata.HTTPAuth != nil {
		link["auth:refs"] = []string{"oauth2-token"}
	}
}

func addCollectionSTACMetadata(collection map[string]interface{}, metadata *share.STACMetadata, assetsURL, catalogPath string) {
	if metadata == nil {
		return
	}
	if metadata.HTTPAuth != nil {
		collection["auth:schemes"] = map[string]interface{}{
			"oauth2-token": map[string]interface{}{
				"type": "http", "scheme": "bearer", "description": authDescription(metadata.HTTPAuth),
			},
		}
		addExtension(collection, authExtensionURL)
		links, _ := collection["links"].([]map[string]interface{})
		for _, link := range links {
			addHTTPLinkRef(link, metadata)
		}
	}
	if metadata.S3 == nil || catalogPath == "" {
		return
	}
	asset := map[string]interface{}{
		"href": strings.TrimRight(assetsURL, "/") + (&url.URL{Path: "/" + catalogPath}).EscapedPath() + "?presign&followRedirect",
		"type": "application/vnd.apache.parquet", "roles": []string{"metadata"},
		"alternate": map[string]interface{}{"s3": s3Alternate(catalogPath, metadata.S3)},
	}
	if metadata.HTTPAuth != nil {
		asset["auth:refs"] = []string{"oauth2-token"}
	}
	collection["assets"] = map[string]interface{}{"catalog": asset}
	collection["storage:schemes"] = map[string]interface{}{"s3-export": s3StorageScheme(metadata.S3)}
	addExtension(collection, storageExtensionURL)
	addExtension(collection, alternateExtensionURL)
	if metadata.S3.Auth != nil {
		schemes, _ := collection["auth:schemes"].(map[string]interface{})
		if schemes == nil {
			schemes = map[string]interface{}{}
			collection["auth:schemes"] = schemes
		}
		addAuthScheme(collection, schemes, "s3-export", s3AuthScheme(metadata.S3))
	}
}
