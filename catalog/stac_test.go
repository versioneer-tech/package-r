package catalog

import (
	"reflect"
	"strings"
	"testing"

	"github.com/versioneer-tech/package-r/share"
)

func TestSTACMetadataRendersS3AlternateForRelativeAsset(t *testing.T) {
	entry := map[string]interface{}{
		"type": "Feature", "stac_version": "1.1.0", "id": "vienna-one",
		"stac_extensions": []interface{}{"https://stac-extensions.github.io/projection/v2.0.0/schema.json"},
		"properties":      map[string]interface{}{"datetime": "2026-02-18T10:00:00Z"},
		"assets": map[string]interface{}{
			"rgb":      map[string]interface{}{"href": "./vienna-one/rgb.tif"},
			"external": map[string]interface{}{"href": "https://external.example/file.tif"},
		},
	}
	metadata := &share.STACMetadata{S3: &share.STACS3{
		EndpointURL: "https://example.lab.platform.acme.com", Bucket: "public", Region: "eu-central-1",
	}}
	addItemSTACMetadata(entry, metadata, nil)
	rewriteAssetHrefs(entry, "https://example.lab.platform.acme.com/api/public/share/public", "/bucket/public", nil)
	addHTTPItemRefs(entry, "https://example.lab.platform.acme.com/api/public/share/public", metadata)

	extensions := entry["stac_extensions"].([]interface{})
	for _, extension := range []string{storageExtensionURL, alternateExtensionURL} {
		if !containsExtension(extensions, extension) {
			t.Fatalf("missing %s: %#v", extension, extensions)
		}
	}
	if containsExtension(extensions, authExtensionURL) {
		t.Fatalf("public Item unexpectedly declares authentication: %#v", extensions)
	}
	properties := entry["properties"].(map[string]interface{})
	storage := properties["storage:schemes"].(map[string]interface{})["s3-export"].(map[string]interface{})
	if storage["platform"] != "https://example.lab.platform.acme.com" || storage["bucket"] != "public" {
		t.Fatalf("wrong S3 storage scheme: %#v", storage)
	}
	assets := entry["assets"].(map[string]interface{})
	rgb := assets["rgb"].(map[string]interface{})
	if rgb["href"] != "https://example.lab.platform.acme.com/api/public/share/public/vienna-one/rgb.tif?presign&followRedirect" {
		t.Fatalf("wrong HTTP href: %#v", rgb)
	}
	if _, exists := rgb["auth:refs"]; exists {
		t.Fatal("public HTTP asset unexpectedly requires authentication")
	}
	s3 := rgb["alternate"].(map[string]interface{})["s3"].(map[string]interface{})
	if s3["href"] != "s3://public/vienna-one/rgb.tif" ||
		!reflect.DeepEqual(s3["storage:refs"], []string{"s3-export"}) {
		t.Fatalf("wrong S3 alternate: %#v", s3)
	}
	if _, exists := s3["auth:refs"]; exists {
		t.Fatalf("public S3 alternate unexpectedly requires signing: %#v", s3)
	}
	external := assets["external"].(map[string]interface{})
	if external["href"] != "https://external.example/file.tif" || external["alternate"] != nil {
		t.Fatalf("external asset changed: %#v", external)
	}
	collection := CollectionFromItems("public", "https://example.lab.platform.acme.com/api/public/catalog/public", "", entry, metadata,
		"https://example.lab.platform.acme.com/api/public/share/public", "catalogs/catalog #1.parquet")
	if _, exists := collection["auth:schemes"]; exists {
		t.Fatal("public Collection unexpectedly declares authentication")
	}
	catalog := collection["assets"].(map[string]interface{})["catalog"].(map[string]interface{})
	if catalog["href"] != "https://example.lab.platform.acme.com/api/public/share/public/catalogs/catalog%20%231.parquet?presign&followRedirect" {
		t.Fatalf("wrong HTTP catalog asset: %#v", catalog)
	}
	s3Catalog := catalog["alternate"].(map[string]interface{})["s3"].(map[string]interface{})
	if s3Catalog["href"] != "s3://public/catalogs/catalog%20%231.parquet" || s3Catalog["auth:refs"] != nil {
		t.Fatalf("public S3 catalog asset requires signing: %#v", s3Catalog)
	}
}

func TestSTACMetadataRendersPrivateS3Alternate(t *testing.T) {
	metadata := &share.STACMetadata{
		HTTPAuth: &share.STACHTTPAuth{STACAuth: share.STACAuth{IssuerURL: "https://identity.acme.com/realms/acme", Audience: "example", RequiredRoles: []string{"example"}}},
		S3: &share.STACS3{
			EndpointURL: "https://example.lab.platform.acme.com", Bucket: "composite", SigningID: "example.s3.composite",
			Auth: &share.STACAuth{
				IssuerURL: "https://identity.acme.com/realms/acme", Audience: "example",
				DiscoveryURL:   "https://identity.acme.com/realms/acme/.well-known/openid-configuration",
				RequiredScopes: []string{"s3:read"}, LoginScopes: []string{"openid", "s3_exports"}, RequiredRoles: []string{"s3_composite"},
			},
		},
	}
	entry := map[string]interface{}{
		"type": "Feature", "stac_version": "1.1.0", "id": "composite",
		"properties": map[string]interface{}{"datetime": "2026-02-18T10:00:00Z"},
		"assets":     map[string]interface{}{"rgb": map[string]interface{}{"href": "./rgb.tif"}},
	}
	addItemSTACMetadata(entry, metadata, nil)
	rewriteAssetHrefs(entry, "https://example.lab.platform.acme.com/api/public/share/composite", "/bucket/composite", nil)
	addHTTPItemRefs(entry, "https://example.lab.platform.acme.com/api/public/share/composite", metadata)
	asset := entry["assets"].(map[string]interface{})["rgb"].(map[string]interface{})
	if !reflect.DeepEqual(asset["auth:refs"], []string{"oauth2-token"}) {
		t.Fatalf("missing HTTP auth ref: %#v", asset)
	}
	s3 := asset["alternate"].(map[string]interface{})["s3"].(map[string]interface{})
	if s3["href"] != "s3://composite/rgb.tif" || !reflect.DeepEqual(s3["auth:refs"], []string{"s3-export"}) {
		t.Fatalf("missing S3 auth ref: %#v", s3)
	}
	schemes := entry["properties"].(map[string]interface{})["auth:schemes"].(map[string]interface{})
	scheme := schemes["s3-export"].(map[string]interface{})
	if scheme["type"] != "s3" {
		t.Fatalf("wrong S3 auth type: %#v", scheme)
	}
	description := scheme["description"].(string)
	for _, value := range []string{
		"Issuer: https://identity.acme.com/realms/acme", "Audience: example",
		"Discovery: https://identity.acme.com/realms/acme/.well-known/openid-configuration",
		"Required scopes: s3:read", "Login scopes: openid, s3_exports", "Required roles: s3_composite", "example.s3.composite",
	} {
		if !strings.Contains(description, value) {
			t.Fatalf("missing %q in S3 auth description: %q", value, description)
		}
	}
	collection := CollectionFromItems("composite", "https://example.lab.platform.acme.com/api/public/catalog/composite", "", entry, metadata,
		"https://example.lab.platform.acme.com/api/public/share/composite", "catalog.parquet")
	if !reflect.DeepEqual(collection["auth:schemes"].(map[string]interface{})["s3-export"], scheme) {
		t.Fatalf("Collection lost S3 authentication fields: %#v", collection["auth:schemes"])
	}
	catalog := collection["assets"].(map[string]interface{})["catalog"].(map[string]interface{})
	if !reflect.DeepEqual(catalog["auth:refs"], []string{"oauth2-token"}) {
		t.Fatalf("missing HTTP catalog auth ref: %#v", catalog)
	}
	s3Catalog := catalog["alternate"].(map[string]interface{})["s3"].(map[string]interface{})
	if s3Catalog["href"] != "s3://composite/catalog.parquet" ||
		!reflect.DeepEqual(s3Catalog["auth:refs"], []string{"s3-export"}) {
		t.Fatalf("wrong private S3 catalog asset: %#v", s3Catalog)
	}
}

func TestSTACMetadataRendersPrivateHTTPWithoutS3(t *testing.T) {
	metadata := &share.STACMetadata{HTTPAuth: &share.STACHTTPAuth{STACAuth: share.STACAuth{
		IssuerURL: "https://identity.acme.com/realms/acme", Audience: "example", RequiredRoles: []string{"example"},
		DiscoveryURL:   "https://identity.acme.com/realms/acme/.well-known/openid-configuration",
		RequiredScopes: []string{"exports:read"}, LoginScopes: []string{"openid", "profile"},
	}}}
	entry := map[string]interface{}{
		"type": "Feature", "stac_version": "1.1.0", "id": "composite",
		"properties": map[string]interface{}{"datetime": "2026-02-18T10:00:00Z"},
		"assets":     map[string]interface{}{"rgb": map[string]interface{}{"href": "./rgb.tif"}},
	}
	addItemSTACMetadata(entry, metadata, nil)
	rewriteAssetHrefs(entry, "https://example.lab.platform.acme.com/api/public/share/composite", "/bucket/composite", nil)
	addHTTPItemRefs(entry, "https://example.lab.platform.acme.com/api/public/share/composite", metadata)
	wantScheme := map[string]interface{}{
		"type": "http", "scheme": "bearer",
		"description": "Issuer: https://identity.acme.com/realms/acme; Audience: example; " +
			"Discovery: https://identity.acme.com/realms/acme/.well-known/openid-configuration; " +
			"Required scopes: exports:read; Login scopes: openid, profile; Required roles: example.",
	}
	if !reflect.DeepEqual(entry["properties"].(map[string]interface{})["auth:schemes"], map[string]interface{}{"oauth2-token": wantScheme}) {
		t.Fatalf("Item lost HTTP authentication fields: %#v", entry["properties"])
	}
	if !reflect.DeepEqual(entry["stac_extensions"], []interface{}{authExtensionURL}) {
		t.Fatalf("wrong HTTP-only Item extensions: %#v", entry["stac_extensions"])
	}
	if !reflect.DeepEqual(entry["assets"].(map[string]interface{})["rgb"].(map[string]interface{})["auth:refs"], []string{"oauth2-token"}) {
		t.Fatalf("missing HTTP auth ref: %#v", entry["assets"])
	}
	if _, exists := entry["properties"].(map[string]interface{})["storage:schemes"]; exists {
		t.Fatal("S3 storage was rendered without metadata")
	}
	collection := CollectionFromItems("composite", "https://example.lab.platform.acme.com/api/public/catalog/composite", "", entry, metadata, "", "")
	if !reflect.DeepEqual(collection["stac_extensions"], []interface{}{authExtensionURL}) ||
		!reflect.DeepEqual(collection["auth:schemes"], map[string]interface{}{"oauth2-token": wantScheme}) {
		t.Fatalf("wrong HTTP-only Collection authentication: %#v", collection)
	}
	for _, link := range collection["links"].([]map[string]interface{}) {
		if !reflect.DeepEqual(link["auth:refs"], []string{"oauth2-token"}) {
			t.Fatalf("missing protected Collection link: %#v", link)
		}
	}
}

func TestSTACMetadataRendersHTTPIdentityAlternativesWithoutS3(t *testing.T) {
	metadata := &share.STACMetadata{
		HTTPAuth: &share.STACHTTPAuth{
			STACAuth:     share.STACAuth{IssuerURL: "https://identity.acme.com/realms/acme", Audience: "example"},
			IdentityRefs: []string{"platform-identity", "other-identity"},
		},
		Identities: map[string]share.STACIdentity{
			"platform-identity": {
				DiscoveryURL: "https://identity.acme.com/realms/acme/.well-known/openid-configuration",
				TokenRequest: share.STACTokenRequest{ClientID: "eoapi", Scope: "openid exports:read"},
			},
			"other-identity": {
				DiscoveryURL: "https://identity.other.example/.well-known/openid-configuration",
				TokenRequest: share.STACTokenRequest{ClientID: "external-client", Scope: "openid data:read"},
			},
		},
	}
	if err := share.ValidateSTACMetadata(metadata); err != nil {
		t.Fatal(err)
	}
	entry := map[string]interface{}{
		"type": "Feature", "id": "composite", "stac_version": "1.1.0",
		"properties": map[string]interface{}{"datetime": "2026-02-18T10:00:00Z"},
		"assets":     map[string]interface{}{"rgb": map[string]interface{}{"href": "./rgb.tif"}},
	}
	addItemSTACMetadata(entry, metadata, nil)
	rewriteAssetHrefs(entry, "https://example.lab.platform.acme.com/api/public/share/composite", "/bucket/composite", nil)
	addHTTPItemRefs(entry, "https://example.lab.platform.acme.com/api/public/share/composite", metadata)
	schemes := entry["properties"].(map[string]interface{})["auth:schemes"].(map[string]interface{})
	wantBearer := map[string]interface{}{
		"type": "http", "scheme": "bearer", "auth:refs": []string{"platform-identity", "other-identity"},
		"description": "Issuer: https://identity.acme.com/realms/acme; Audience: example.",
	}
	if len(schemes) != 3 || !reflect.DeepEqual(schemes["oauth2-token"], wantBearer) {
		t.Fatalf("wrong HTTP authentication schemes: %#v", schemes)
	}
	for _, name := range metadata.HTTPAuth.IdentityRefs {
		identity := schemes[name].(map[string]interface{})
		if identity["type"] != "openIdConnect" || identity["openIdConnectUrl"] != metadata.Identities[name].DiscoveryURL ||
			!reflect.DeepEqual(identity["tokenRequest"], map[string]interface{}{
				"client_id": metadata.Identities[name].TokenRequest.ClientID, "scope": metadata.Identities[name].TokenRequest.Scope,
			}) {
			t.Fatalf("wrong token request for %s: %#v", name, identity)
		}
	}
	asset := entry["assets"].(map[string]interface{})["rgb"].(map[string]interface{})
	if !reflect.DeepEqual(asset["auth:refs"], []string{"oauth2-token"}) || asset["alternate"] != nil {
		t.Fatalf("wrong HTTP asset authentication: %#v", asset)
	}
	collection := CollectionFromItems("composite", "https://example.lab.platform.acme.com/api/public/catalog/composite", "", entry, metadata, "", "")
	if !reflect.DeepEqual(collection["auth:schemes"], schemes) {
		t.Fatalf("Collection lost HTTP identity alternatives: %#v", collection["auth:schemes"])
	}
	for _, link := range collection["links"].([]map[string]interface{}) {
		if !reflect.DeepEqual(link["auth:refs"], []string{"oauth2-token"}) {
			t.Fatalf("wrong Collection link authentication: %#v", link)
		}
	}
}

func TestSTACMetadataRendersJWTIdentityAlternatives(t *testing.T) {
	metadata := &share.STACMetadata{
		S3: &share.STACS3{
			EndpointURL: "https://example.lab.platform.acme.com", Bucket: "composite",
			IdentityRefs: []string{"other-identity", "default-scopes", "platform-identity"},
			CredentialProvider: &share.STACCredentialProvider{
				Type: "jwtSessionToken", SigningKeyID: "example.s3.composite", SigningValue: "example.s3.composite",
			},
		},
		Identities: map[string]share.STACIdentity{
			"platform-identity": {
				DiscoveryURL: "https://identity.acme.com/realms/acme/.well-known/openid-configuration",
				TokenRequest: share.STACTokenRequest{ClientID: "eoapi", Scope: "openid s3_exports"},
			},
			"other-identity": {
				DiscoveryURL: "https://identity.other.example/.well-known/openid-configuration",
				TokenRequest: share.STACTokenRequest{ClientID: "external-client", Scope: "openid data:read"},
			},
			"default-scopes": {
				DiscoveryURL: "https://other.example/.well-known/openid-configuration",
				TokenRequest: share.STACTokenRequest{ClientID: "configured-client"},
			},
		},
	}
	if err := share.ValidateSTACMetadata(metadata); err != nil {
		t.Fatal(err)
	}
	entry := map[string]interface{}{
		"type": "Feature", "id": "composite", "stac_version": "1.1.0",
		"properties": map[string]interface{}{"datetime": "2026-02-18T10:00:00Z"},
		"assets":     map[string]interface{}{"rgb": map[string]interface{}{"href": "./rgb.tif"}},
	}
	addItemSTACMetadata(entry, metadata, nil)
	wantSchemes := map[string]interface{}{
		"s3-export": map[string]interface{}{
			"type": "s3", "auth:refs": []string{"other-identity", "default-scopes", "platform-identity"},
			"credentialProvider": map[string]interface{}{
				"type": "jwtSessionToken", "signingKeyId": "example.s3.composite", "signingValue": "example.s3.composite",
				"subjectTokenType": "urn:ietf:params:oauth:token-type:access_token",
			},
		},
		"platform-identity": map[string]interface{}{
			"type": "openIdConnect", "openIdConnectUrl": "https://identity.acme.com/realms/acme/.well-known/openid-configuration",
			"tokenRequest": map[string]interface{}{"client_id": "eoapi", "scope": "openid s3_exports"},
		},
		"other-identity": map[string]interface{}{
			"type": "openIdConnect", "openIdConnectUrl": "https://identity.other.example/.well-known/openid-configuration",
			"tokenRequest": map[string]interface{}{"client_id": "external-client", "scope": "openid data:read"},
		},
		"default-scopes": map[string]interface{}{
			"type": "openIdConnect", "openIdConnectUrl": "https://other.example/.well-known/openid-configuration",
			"tokenRequest": map[string]interface{}{"client_id": "configured-client"},
		},
	}
	if got := entry["properties"].(map[string]interface{})["auth:schemes"]; !reflect.DeepEqual(got, wantSchemes) {
		t.Fatalf("wrong Item authentication alternatives: %#v", got)
	}
	rgb := entry["assets"].(map[string]interface{})["rgb"].(map[string]interface{})
	s3 := rgb["alternate"].(map[string]interface{})["s3"].(map[string]interface{})
	if !reflect.DeepEqual(s3["auth:refs"], []string{"s3-export"}) || rgb["auth:refs"] != nil {
		t.Fatalf("wrong asset authentication: %#v", rgb)
	}
	collection := CollectionFromItems("composite", "https://example.lab.platform.acme.com/api/public/catalog/composite", "", entry, metadata,
		"https://example.lab.platform.acme.com/api/public/share/composite", "catalog.parquet")
	if !reflect.DeepEqual(collection["auth:schemes"], wantSchemes) {
		t.Fatalf("wrong Collection authentication alternatives: %#v", collection["auth:schemes"])
	}
	catalog := collection["assets"].(map[string]interface{})["catalog"].(map[string]interface{})
	s3Catalog := catalog["alternate"].(map[string]interface{})["s3"].(map[string]interface{})
	if !reflect.DeepEqual(s3Catalog["auth:refs"], []string{"s3-export"}) || catalog["auth:refs"] != nil {
		t.Fatalf("wrong catalog authentication: %#v", catalog)
	}
}

func TestSTACS3AlternateUsesSameObjectAsHTTP(t *testing.T) {
	for _, href := range []string{"scene/rgb.tif", "scene/rgb.tif?source=one#preview"} {
		t.Run(href, func(t *testing.T) {
			entry := map[string]interface{}{
				"properties": map[string]interface{}{},
				"assets": map[string]interface{}{
					"rgb": map[string]interface{}{"href": href},
				},
			}
			metadata := &share.STACMetadata{S3: &share.STACS3{
				EndpointURL: "https://example.lab.platform.acme.com", Bucket: "export",
			}}
			mappings := []AssetMapping{{From: "scene/", To: "mapped/scene"}}
			addItemSTACMetadata(entry, metadata, mappings)
			rewriteAssetHrefs(entry, "https://example.lab.platform.acme.com/api/public/share/export", "/bucket/export", mappings)
			asset := entry["assets"].(map[string]interface{})["rgb"].(map[string]interface{})
			if asset["href"] != "https://example.lab.platform.acme.com/api/public/share/export/mapped/scene/rgb.tif?presign&followRedirect" {
				t.Fatalf("wrong mapped HTTP asset: %#v", asset)
			}
			alternate := asset["alternate"].(map[string]interface{})["s3"].(map[string]interface{})
			if alternate["href"] != "s3://export/mapped/scene/rgb.tif" {
				t.Fatalf("S3 alternate does not identify the mapped object: %#v", alternate)
			}
		})
	}
}

func TestExternalAssetItemKeepsShareCollection(t *testing.T) {
	entry := map[string]interface{}{
		"id":         "external-item",
		"collection": "source-scenes",
		"datetime":   "2026-01-01T00:00:00Z",
		"assets": map[string]interface{}{
			"rgb": map[string]interface{}{"href": "https://external.example/rgb.tif"},
		},
	}
	if err := normalizeItemProperties(entry); err != nil {
		t.Fatal(err)
	}
	addItemLinks(entry, &QueryOptions{
		AssetsURL:       "https://example.lab.platform.acme.com/api/public/share/export",
		CatalogEndpoint: "https://example.lab.platform.acme.com/api/public/catalog/export/",
		CollectionID:    "export",
		STAC: &share.STACMetadata{HTTPAuth: &share.STACHTTPAuth{STACAuth: share.STACAuth{
			IssuerURL: "https://identity.acme.com/realms/acme", Audience: "example",
		}}},
	})
	links := entry["links"].([]map[string]interface{})
	if len(links) != 2 || links[0]["href"] != "https://example.lab.platform.acme.com/api/public/catalog/export?item=external-item" ||
		links[1]["rel"] != "collection" || links[1]["href"] != "https://example.lab.platform.acme.com/api/public/catalog/export" {
		t.Fatalf("missing Collection link for an external asset Item: %#v", links)
	}
	if !reflect.DeepEqual(links[0]["auth:refs"], []string{"oauth2-token"}) {
		t.Fatalf("missing Collection authentication reference: %#v", links[0])
	}
	if entry["collection"] != "export" || entry["properties"].(map[string]interface{})["collection"] != "source-scenes" {
		t.Fatalf("wrong share or source collection: %#v", entry)
	}
}

func containsExtension(extensions []interface{}, target string) bool {
	for _, extension := range extensions {
		if extension == target {
			return true
		}
	}
	return false
}
