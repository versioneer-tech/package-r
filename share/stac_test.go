package share

import "testing"

func TestParseSTACMetadataRejectsIncompleteSettings(t *testing.T) {
	for _, value := range []string{
		`{"httpAuth":{"issuerUrl":"https://issuer.example"}}`,
		`{"s3":{"endpointUrl":"https://example.lab.platform.acme.com","bucket":""}}`,
		`{"s3":{"endpointUrl":"https://example.lab.platform.acme.com","bucket":"export/path"}}`,
		`{"s3":{"endpointUrl":"https://example.lab.platform.acme.com?token=secret","bucket":"export"}}`,
		`{"s3":{"endpointUrl":"https://example.lab.platform.acme.com","bucket":"export","signingId":"example.s3.export"}}`,
		`null`,
		`{"unknown":true}`,
	} {
		if _, err := ParseSTACMetadata(value); err == nil {
			t.Fatalf("expected invalid STAC metadata to fail: %s", value)
		}
	}
}
