package share

import (
	"encoding/json"
	"fmt"
	"io"
	"net/url"
	"strings"
)

// ParseSTACMetadata reads the per-share STAC presentation settings.
// It discards unknown fields so producers can add optional settings.
func ParseSTACMetadata(value string) (*STACMetadata, error) {
	if value == "" {
		return nil, nil
	}
	if strings.TrimSpace(value) == "null" {
		return nil, fmt.Errorf("STAC metadata must be an object")
	}
	decoder := json.NewDecoder(strings.NewReader(value))
	var metadata STACMetadata
	if err := decoder.Decode(&metadata); err != nil {
		return nil, fmt.Errorf("invalid STAC metadata: %w", err)
	}
	var extra interface{}
	if err := decoder.Decode(&extra); err != io.EOF {
		return nil, fmt.Errorf("STAC metadata must contain one object")
	}
	if err := ValidateSTACMetadata(&metadata); err != nil {
		return nil, err
	}
	return &metadata, nil
}

// ValidateSTACMetadata checks fields used in generated STAC documents.
func ValidateSTACMetadata(metadata *STACMetadata) error {
	if metadata == nil {
		return nil
	}
	for name, identity := range metadata.Identities {
		if err := validateSTACIdentity(name, identity); err != nil {
			return fmt.Errorf("STAC identity %q: %w", name, err)
		}
	}
	if metadata.HTTPAuth != nil {
		if err := validateHTTPAuth(metadata.HTTPAuth, metadata.Identities); err != nil {
			return fmt.Errorf("HTTP STAC auth: %w", err)
		}
	}
	if metadata.S3 == nil {
		return nil
	}
	return validateS3Metadata(metadata.S3, metadata.Identities)
}

func validateHTTPAuth(auth *STACHTTPAuth, identities map[string]STACIdentity) error {
	if err := validateSTACAuth(&auth.STACAuth); err != nil {
		return err
	}
	if err := validateIdentityRefs(auth.IdentityRefs, identities); err != nil {
		return err
	}
	if len(auth.IdentityRefs) != 0 && len(auth.LoginScopes) != 0 {
		return fmt.Errorf("put login scopes in each identity's tokenRequest.scope")
	}
	return nil
}

func validateS3Metadata(s3 *STACS3, identities map[string]STACIdentity) error {
	if err := validateMetadataURL(s3.EndpointURL); err != nil {
		return fmt.Errorf("S3 endpoint: %w", err)
	}
	if s3.Bucket == "" || strings.ContainsAny(s3.Bucket, "/?#@ \\:") {
		return fmt.Errorf("S3 bucket must be a non-empty name")
	}
	if s3.Auth == nil && s3.CredentialProvider == nil && s3.SigningID != "" {
		return fmt.Errorf("S3 signing ID requires S3 authentication metadata")
	}
	if s3.Auth != nil {
		if err := validateSTACAuth(s3.Auth); err != nil {
			return fmt.Errorf("S3 STAC auth: %w", err)
		}
	}
	return validateS3Credentials(s3, identities)
}

func validateS3Credentials(s3 *STACS3, identities map[string]STACIdentity) error {
	provider := s3.CredentialProvider
	if provider == nil {
		if len(s3.IdentityRefs) != 0 {
			return fmt.Errorf("S3 identity references require a credential provider")
		}
		return nil
	}
	if err := validateCredentialProvider(provider); err != nil {
		return err
	}
	if s3.SigningID != "" {
		return fmt.Errorf("S3 signing ID and credential provider cannot both be set")
	}
	if len(s3.IdentityRefs) == 0 {
		return fmt.Errorf("S3 credential provider requires at least one identity")
	}
	if s3.Auth != nil && len(s3.Auth.LoginScopes) != 0 {
		return fmt.Errorf("S3 credential provider requires login scopes in each identity's tokenRequest.scope")
	}
	if err := validateIdentityRefs(s3.IdentityRefs, identities); err != nil {
		return fmt.Errorf("S3 STAC auth: %w", err)
	}
	return nil
}

func validateIdentityRefs(refs []string, identities map[string]STACIdentity) error {
	seen := make(map[string]bool, len(refs))
	for _, name := range refs {
		if _, ok := identities[name]; !ok {
			return fmt.Errorf("unknown identity reference %q", name)
		}
		if seen[name] {
			return fmt.Errorf("duplicate identity reference %q", name)
		}
		seen[name] = true
	}
	return nil
}

func validateCredentialProvider(provider *STACCredentialProvider) error {
	if provider.Type != "jwtSessionToken" {
		return fmt.Errorf("S3 credential provider type must be jwtSessionToken")
	}
	for _, value := range []string{provider.SigningKeyID, provider.SigningValue} {
		if strings.TrimSpace(value) == "" || strings.ContainsAny(value, "\r\n") {
			return fmt.Errorf("S3 signing values must be non-empty single-line public values")
		}
	}
	return nil
}

func validateSTACIdentity(name string, identity STACIdentity) error {
	if name == "" || name == "oauth2-token" || name == "s3-export" || strings.IndexFunc(name, func(r rune) bool {
		return (r < 'a' || r > 'z') && (r < 'A' || r > 'Z') && (r < '0' || r > '9') && !strings.ContainsRune("._-", r)
	}) != -1 {
		return fmt.Errorf("name must use letters, digits, '.', '_' or '-'; oauth2-token and s3-export are reserved")
	}
	if err := validateMetadataURL(identity.DiscoveryURL); err != nil {
		return fmt.Errorf("discovery URL: %w", err)
	}
	if strings.TrimSpace(identity.TokenRequest.ClientID) == "" || strings.IndexFunc(identity.TokenRequest.ClientID, func(r rune) bool {
		return r < 0x20 || r > 0x7e
	}) != -1 {
		return fmt.Errorf("requires a printable ASCII client_id")
	}
	return validateTokenRequestScope(identity.TokenRequest.Scope)
}

func validateTokenRequestScope(scope string) error {
	if scope == "" {
		return nil
	}
	// OAuth scope tokens use ASCII and one space between tokens (RFC 6749).
	for _, token := range strings.Split(scope, " ") {
		if token == "" || strings.IndexFunc(token, func(r rune) bool {
			return r < 0x21 || r > 0x7e || r == '"' || r == '\\'
		}) != -1 {
			return fmt.Errorf("tokenRequest.scope must contain space-separated OAuth scope tokens")
		}
	}
	return nil
}

func validateSTACAuth(auth *STACAuth) error {
	if err := validateMetadataURL(auth.IssuerURL); err != nil {
		return fmt.Errorf("issuer: %w", err)
	}
	if auth.DiscoveryURL != "" {
		if err := validateMetadataURL(auth.DiscoveryURL); err != nil {
			return fmt.Errorf("discovery URL: %w", err)
		}
	}
	if strings.TrimSpace(auth.Audience) == "" {
		return fmt.Errorf("audience is required")
	}
	values := append(append([]string{}, auth.RequiredScopes...), auth.LoginScopes...)
	values = append(values, auth.RequiredRoles...)
	for _, value := range values {
		if strings.TrimSpace(value) == "" || strings.ContainsAny(value, "\r\n") {
			return fmt.Errorf("scopes and roles must be non-empty single-line values")
		}
	}
	return nil
}

func validateMetadataURL(value string) error {
	parsed, err := url.Parse(value)
	if err != nil || (parsed.Scheme != "http" && parsed.Scheme != "https") || parsed.Host == "" || parsed.User != nil || parsed.RawQuery != "" || parsed.Fragment != "" {
		return fmt.Errorf("must be an HTTP(S) URL without credentials, query, or fragment")
	}
	return nil
}
