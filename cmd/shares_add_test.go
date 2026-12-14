package cmd

import (
	"testing"

	"golang.org/x/crypto/bcrypt"
)

func TestSharesAddKeepsCatalogEmptyByDefault(t *testing.T) {
	dbPath, configPath, rootPath := newConfigTestDB(t)

	runPackageRCommand(t, "--config", configPath, "--database", dbPath, "config", "init", "--root", rootPath)
	runPackageRCommand(t, "--config", configPath, "--database", dbPath, "users", "add", "admin", "my-password")
	runPackageRCommand(t, "--config", configPath, "--database", dbPath, "shares", "add", "admin", "my-share", "/files")

	link, err := openTestStorage(t, dbPath).Share.GetByHash("my-share")
	if err != nil {
		t.Fatal(err)
	}
	if link.CatalogURL != "" {
		t.Fatalf("expected no catalog, got %q", link.CatalogURL)
	}
	if link.Expire != 0 {
		t.Fatalf("expected no expiration, got %d", link.Expire)
	}
	if len(link.AssetMappings) != 0 {
		t.Fatalf("expected no asset mappings, got %#v", link.AssetMappings)
	}
	if link.STAC != nil {
		t.Fatalf("expected no STAC metadata, got %#v", link.STAC)
	}
	if link.PasswordHash != "" || link.Token != "" {
		t.Fatal("expected an unprotected share")
	}
}

func TestSharesAddAllowsSamePath(t *testing.T) {
	dbPath, configPath, rootPath := newConfigTestDB(t)

	runPackageRCommand(t, "--config", configPath, "--database", dbPath, "config", "init", "--root", rootPath)
	runPackageRCommand(t, "--config", configPath, "--database", dbPath, "users", "add", "admin", "my-password")
	for _, hash := range []string{"public", "composite"} {
		runPackageRCommand(t, "--config", configPath, "--database", dbPath, "shares", "add", "admin", hash, "/files")
	}

	store := openTestStorage(t, dbPath)
	for _, hash := range []string{"public", "composite"} {
		link, err := store.Share.GetByHash(hash)
		if err != nil {
			t.Fatal(err)
		}
		if link.Path != "/files" || link.Expire != 0 {
			t.Fatalf("expected a permanent share at /files, got %#v", link)
		}
	}
}

func TestSharesAddStoresOptionalConfiguration(t *testing.T) {
	dbPath, configPath, rootPath := newConfigTestDB(t)

	runPackageRCommand(t, "--config", configPath, "--database", dbPath, "config", "init", "--root", rootPath)
	runPackageRCommand(t, "--config", configPath, "--database", dbPath, "users", "add", "admin", "my-password")
	runPackageRCommand(
		t,
		"--config", configPath,
		"--database", dbPath,
		"shares", "add", "admin", "my-share", "/files",
		"--password", "my-password",
		"--description", "Example data",
		"--expiration", "30d",
		"--catalog-name", "catalogs/items.parquet",
		"--asset-mappings", `[{"from":"s3://data/","to":"."}]`,
		"--stac-metadata", `{"httpAuth":{"issuerUrl":"https://identity.acme.com/realms/acme","audience":"example","requiredRoles":["example"]},"s3":{"endpointUrl":"https://example.lab.platform.acme.com","bucket":"export","region":"eu-central-1","signingId":"example.s3.export","auth":{"issuerUrl":"https://identity.acme.com/realms/acme","audience":"example","loginScopes":["openid","s3_exports"],"requiredRoles":["s3_export"]}}}`,
	)

	link, err := openTestStorage(t, dbPath).Share.GetByHash("my-share")
	if err != nil {
		t.Fatal(err)
	}
	if err := bcrypt.CompareHashAndPassword([]byte(link.PasswordHash), []byte("my-password")); err != nil {
		t.Fatalf("configured password does not match the stored password hash: %v", err)
	}
	if link.Token == "" {
		t.Fatal("expected a protected share token")
	}
	if link.Description != "Example data" {
		t.Fatalf("unexpected description: %q", link.Description)
	}
	if link.Expire == 0 {
		t.Fatal("expected an expiration")
	}
	if link.CatalogURL != "/files/catalogs/items.parquet" {
		t.Fatalf("unexpected catalog URL: %q", link.CatalogURL)
	}
	if len(link.AssetMappings) != 1 || link.AssetMappings[0].From != "s3://data/" || link.AssetMappings[0].To != "." {
		t.Fatalf("unexpected catalog asset mappings: %#v", link.AssetMappings)
	}
	if link.STAC == nil || link.STAC.HTTPAuth == nil || link.STAC.S3 == nil ||
		link.STAC.HTTPAuth.Audience != "example" || link.STAC.S3.Bucket != "export" ||
		link.STAC.S3.Auth == nil || len(link.STAC.S3.Auth.LoginScopes) != 2 {
		t.Fatalf("STAC metadata was not saved: %#v", link.STAC)
	}
}

func TestSharesAddUpdatesSTACMetadata(t *testing.T) {
	dbPath, configPath, rootPath := newConfigTestDB(t)
	runPackageRCommand(t, "--config", configPath, "--database", dbPath, "config", "init", "--root", rootPath)
	runPackageRCommand(t, "--config", configPath, "--database", dbPath, "users", "add", "admin", "my-password")
	runPackageRCommand(t,
		"--config", configPath, "--database", dbPath,
		"shares", "add", "admin", "my-share", "/files",
		"--catalog-name", "catalog.parquet",
		"--stac-metadata", `{
			"future":{"enabled":true},
			"httpAuth":{"issuerUrl":"https://identity.acme.com/realms/acme","audience":"example","identityRefs":["platform-identity","other-identity"]},
			"s3":{
				"endpointUrl":"https://example.lab.platform.acme.com","bucket":"composite",
				"credentialProvider":{"type":"jwtSessionToken","signingKeyId":"example.s3.composite","signingValue":"example.s3.composite"},
				"identityRefs":["platform-identity","other-identity"]
			},
			"identities":{
				"platform-identity":{"discoveryUrl":"https://identity.acme.com/realms/acme/.well-known/openid-configuration","tokenRequest":{"client_id":"eoapi","scope":"openid s3_exports","future":true}},
				"other-identity":{"discoveryUrl":"https://identity.other.example/.well-known/openid-configuration","tokenRequest":{"client_id":"external-client","scope":"openid data:read"}}
			}
		}`,
	)
	t.Run("stored identities", func(t *testing.T) {
		stored, err := openTestStorage(t, dbPath).Share.GetByHash("my-share")
		if err != nil {
			t.Fatal(err)
		}
		if stored.STAC == nil || stored.STAC.S3 == nil || stored.STAC.S3.CredentialProvider == nil ||
			stored.STAC.S3.CredentialProvider.SigningValue != "example.s3.composite" || len(stored.STAC.Identities) != 2 ||
			stored.STAC.HTTPAuth == nil || len(stored.STAC.HTTPAuth.IdentityRefs) != 2 || len(stored.STAC.S3.IdentityRefs) != 2 ||
			stored.STAC.Identities["platform-identity"].TokenRequest.Scope != "openid s3_exports" ||
			stored.STAC.Identities["other-identity"].TokenRequest.Scope != "openid data:read" {
			t.Fatalf("JWT credential metadata was not saved: %#v", stored.STAC)
		}
	})
	runPackageRCommand(t,
		"--config", configPath, "--database", dbPath,
		"shares", "add", "admin", "my-share", "/files",
		"--catalog-name", "catalog.parquet",
		"--stac-metadata", `{"s3":{"endpointUrl":"https://example.lab.platform.acme.com","bucket":"public"}}`,
	)
	link, err := openTestStorage(t, dbPath).Share.GetByHash("my-share")
	if err != nil {
		t.Fatal(err)
	}
	if link.CatalogURL != "/files/catalog.parquet" || link.STAC == nil || link.STAC.S3 == nil ||
		link.STAC.S3.Bucket != "public" || link.STAC.HTTPAuth != nil || link.STAC.S3.Auth != nil ||
		link.STAC.S3.CredentialProvider != nil || len(link.STAC.S3.IdentityRefs) != 0 || len(link.STAC.Identities) != 0 {
		t.Fatalf("updated share kept stale STAC metadata: %#v", link)
	}
}

func TestSharesAddClearsOmittedSettings(t *testing.T) {
	dbPath, configPath, rootPath := newConfigTestDB(t)
	runPackageRCommand(t, "--config", configPath, "--database", dbPath, "config", "init", "--root", rootPath)
	runPackageRCommand(t, "--config", configPath, "--database", dbPath, "users", "add", "admin", "my-password")
	runPackageRCommand(t, "--config", configPath, "--database", dbPath,
		"shares", "add", "admin", "test-share", "/files",
		"--password", "my-password", "--description", "Test data", "--expiration", "1d",
		"--catalog-name", "catalog.parquet", "--asset-mappings", `[{"from":"s3://data/","to":"."}]`,
		"--stac-metadata", `{"s3":{"endpointUrl":"https://objects.example","bucket":"data"}}`,
	)
	runPackageRCommand(t, "--config", configPath, "--database", dbPath, "shares", "add", "admin", "test-share", "/files")
	link, err := openTestStorage(t, dbPath).Share.GetByHash("test-share")
	if err != nil {
		t.Fatal(err)
	}
	if link.PasswordHash != "" || link.Token != "" || link.Description != "" || link.Expire != 0 ||
		link.CatalogURL != "" || len(link.AssetMappings) != 0 || link.STAC != nil {
		t.Fatal("omitted settings remained in the stored share")
	}
}
