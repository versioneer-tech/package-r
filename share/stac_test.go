package share

import (
	"encoding/json"
	"reflect"
	"strings"
	"testing"
)

func TestParseSTACMetadataRejectsIncompleteSettings(t *testing.T) {
	for _, value := range []string{
		`{"httpAuth":{"issuerUrl":"https://issuer.example"}}`,
		`{"s3":{"endpointUrl":"https://example.lab.platform.acme.com","bucket":""}}`,
		`{"s3":{"endpointUrl":"https://example.lab.platform.acme.com","bucket":"export/path"}}`,
		`{"s3":{"endpointUrl":"https://example.lab.platform.acme.com?token=secret","bucket":"export"}}`,
		`{"s3":{"endpointUrl":"https://example.lab.platform.acme.com","bucket":"export","signingId":"example.s3.export"}}`,
		`null`,
		`{"httpAuth":`,
		`{} {}`,
	} {
		if _, err := ParseSTACMetadata(value); err == nil {
			t.Fatalf("expected invalid STAC metadata to fail: %s", value)
		}
	}
}

func TestParseSTACMetadataRejectsInvalidCredentials(t *testing.T) {
	for _, tt := range []struct {
		name   string
		change func(*STACS3)
		want   string
	}{
		{"missing provider", func(s3 *STACS3) { s3.CredentialProvider = nil }, "require a credential provider"},
		{"missing identity", func(s3 *STACS3) { s3.IdentityRefs = nil }, "requires at least one identity"},
		{"unsupported provider", func(s3 *STACS3) { s3.CredentialProvider.Type = "assumeRoleWithWebIdentity" }, "must be jwtSessionToken"},
		{"missing signing key", func(s3 *STACS3) { s3.CredentialProvider.SigningKeyID = "" }, "signing values"},
		{"missing signing value", func(s3 *STACS3) { s3.CredentialProvider.SigningValue = "" }, "signing values"},
		{"conflicting signing ID", func(s3 *STACS3) { s3.SigningID = "example.s3.composite" }, "cannot both be set"},
		{"provider login scopes", func(s3 *STACS3) {
			s3.Auth = &STACAuth{IssuerURL: "https://identity.acme.com/realms/acme", Audience: "example", LoginScopes: []string{"openid"}}
		}, "each identity's tokenRequest.scope"},
	} {
		t.Run(tt.name, func(t *testing.T) {
			metadata := jwtSTACMetadata()
			tt.change(metadata.S3)
			assertInvalidSTACMetadata(t, metadata, tt.want)
		})
	}
}

func TestParseSTACMetadataRejectsInvalidIdentity(t *testing.T) {
	for _, tt := range []struct {
		name     string
		identity STACIdentity
		want     string
	}{
		{"s3-export", STACIdentity{}, "reserved"},
		{"oauth2-token", STACIdentity{}, "reserved"},
		{"", STACIdentity{}, "name must use"},
		{"invalid/name", STACIdentity{}, "name must use"},
		{"platform-identity", STACIdentity{DiscoveryURL: "https://identity.acme.com?token=example"}, "discovery URL"},
		{"platform-identity", STACIdentity{DiscoveryURL: "https://identity.acme.com"}, "client_id"},
		{"platform-identity", STACIdentity{DiscoveryURL: "https://identity.acme.com", TokenRequest: STACTokenRequest{ClientID: "eoapi\n"}}, "client_id"},
	} {
		t.Run(tt.name, func(t *testing.T) {
			metadata := jwtSTACMetadata()
			metadata.Identities = map[string]STACIdentity{tt.name: tt.identity}
			assertInvalidSTACMetadata(t, metadata, tt.want)
		})
	}
	for _, scope := range []string{" openid", "openid ", "openid  s3_exports", "openid\ts3_exports", "openid\ns3_exports", `openid s3\exports`, `openid s3"exports`, "openid föö"} {
		t.Run(scope, func(t *testing.T) {
			metadata := jwtSTACMetadata()
			identity := metadata.Identities["platform-identity"]
			identity.TokenRequest.Scope = scope
			metadata.Identities["platform-identity"] = identity
			assertInvalidSTACMetadata(t, metadata, "scope tokens")
		})
	}
}

func TestParseSTACMetadataDiscardsUnknownFields(t *testing.T) {
	value := `{
		"future":{"enabled":true},
		"httpAuth":{"issuerUrl":"https://identity.acme.com/realms/acme","audience":"example","identityRefs":["platform-identity"],"future":[]},
		"s3":{
			"endpointUrl":"https://example.lab.platform.acme.com","bucket":"composite","identityRefs":["platform-identity"],
			"future":{"nested":[]},
			"auth":{"issuerUrl":"https://identity.acme.com/realms/acme","audience":"example","future":true},
			"credentialProvider":{"type":"jwtSessionToken","signingKeyId":"example.s3.composite","signingValue":"example.s3.composite","future":42}
		},
		"identities":{"platform-identity":{
			"discoveryUrl":"https://identity.acme.com/realms/acme/.well-known/openid-configuration","future":null,
			"tokenRequest":{"client_id":"eoapi","scope":"openid s3_exports","future":[],"client_secret":"discard-this","access_token":"discard-this"}
		}}
	}`
	metadata, err := ParseSTACMetadata(value)
	if err != nil {
		t.Fatal(err)
	}
	want := jwtSTACMetadata()
	want.HTTPAuth = &STACHTTPAuth{
		STACAuth:     STACAuth{IssuerURL: "https://identity.acme.com/realms/acme", Audience: "example"},
		IdentityRefs: []string{"platform-identity"},
	}
	want.S3.Auth = &STACAuth{IssuerURL: "https://identity.acme.com/realms/acme", Audience: "example"}
	if !reflect.DeepEqual(metadata, want) {
		t.Fatalf("known fields changed: got %#v, want %#v", metadata, want)
	}
	encoded, err := json.Marshal(metadata)
	if err != nil {
		t.Fatal(err)
	}
	for _, discarded := range []string{"future", "client_secret", "access_token", "discard-this"} {
		if strings.Contains(string(encoded), discarded) {
			t.Fatalf("unknown field or value %q was retained", discarded)
		}
	}
	if _, err := ParseSTACMetadata(`{"future":{"only":[true]}}`); err != nil {
		t.Fatalf("unknown-only metadata must be accepted: %v", err)
	}
}

func jwtSTACMetadata() *STACMetadata {
	return &STACMetadata{
		S3: &STACS3{
			EndpointURL: "https://example.lab.platform.acme.com", Bucket: "composite", IdentityRefs: []string{"platform-identity"},
			CredentialProvider: &STACCredentialProvider{Type: "jwtSessionToken", SigningKeyID: "example.s3.composite", SigningValue: "example.s3.composite"},
		},
		Identities: map[string]STACIdentity{"platform-identity": {
			DiscoveryURL: "https://identity.acme.com/realms/acme/.well-known/openid-configuration",
			TokenRequest: STACTokenRequest{ClientID: "eoapi", Scope: "openid s3_exports"},
		}},
	}
}

func TestParseSTACMetadataRejectsInvalidIdentityReferences(t *testing.T) {
	for _, target := range []string{"http", "s3"} {
		for _, refs := range [][]string{{"unknown"}, {"platform-identity", "platform-identity"}} {
			t.Run(target+strings.Join(refs, ","), func(t *testing.T) {
				metadata := jwtSTACMetadata()
				if target == "http" {
					metadata.HTTPAuth = &STACHTTPAuth{
						STACAuth:     STACAuth{IssuerURL: "https://identity.acme.com/realms/acme", Audience: "example"},
						IdentityRefs: refs,
					}
				} else {
					metadata.S3.IdentityRefs = refs
				}
				assertInvalidSTACMetadata(t, metadata, "identity reference")
			})
		}
	}
	metadata := jwtSTACMetadata()
	metadata.HTTPAuth = &STACHTTPAuth{
		STACAuth:     STACAuth{IssuerURL: "https://identity.acme.com/realms/acme", Audience: "example", LoginScopes: []string{"openid"}},
		IdentityRefs: []string{"platform-identity"},
	}
	assertInvalidSTACMetadata(t, metadata, "each identity's tokenRequest.scope")
}

func assertInvalidSTACMetadata(t *testing.T, metadata *STACMetadata, want string) {
	t.Helper()
	encoded, err := json.Marshal(metadata)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := ParseSTACMetadata(string(encoded)); err == nil || !strings.Contains(err.Error(), want) {
		t.Fatalf("expected %q, got %v", want, err)
	}
}
