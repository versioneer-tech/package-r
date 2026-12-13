package share

import (
	"encoding/json"
	"fmt"
	"io"
	"net/url"
	"strings"
)

// ParseSTACMetadata reads the per-share STAC presentation settings.
func ParseSTACMetadata(value string) (*STACMetadata, error) {
	if value == "" {
		return nil, nil
	}
	if strings.TrimSpace(value) == "null" {
		return nil, fmt.Errorf("STAC metadata must be an object")
	}
	decoder := json.NewDecoder(strings.NewReader(value))
	decoder.DisallowUnknownFields()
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
	if metadata.HTTPAuth != nil {
		if err := validateSTACAuth(metadata.HTTPAuth); err != nil {
			return fmt.Errorf("HTTP STAC auth: %w", err)
		}
	}
	if metadata.S3 == nil {
		return nil
	}
	if err := validateMetadataURL(metadata.S3.EndpointURL); err != nil {
		return fmt.Errorf("S3 endpoint: %w", err)
	}
	if metadata.S3.Bucket == "" || strings.ContainsAny(metadata.S3.Bucket, "/?#@ \\:") {
		return fmt.Errorf("S3 bucket must be a non-empty name")
	}
	if metadata.S3.Auth == nil && metadata.S3.SigningID != "" {
		return fmt.Errorf("S3 signing ID requires S3 authentication metadata")
	}
	if metadata.S3.Auth != nil {
		if err := validateSTACAuth(metadata.S3.Auth); err != nil {
			return fmt.Errorf("S3 STAC auth: %w", err)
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
