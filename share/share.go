package share

type CreateBody struct {
	Password      string                `json:"password"`
	Expiration    string                `json:"expiration"`
	Description   string                `json:"description"`
	Hash          string                `json:"hash"`
	CatalogName   string                `json:"catalogName"`
	AssetMappings []CatalogAssetMapping `json:"assetMappings"`
	STAC          *STACMetadata         `json:"stac,omitempty"`
}

// STACAuth describes token access and login hints from an external service.
type STACAuth struct {
	IssuerURL      string   `json:"issuerUrl"`
	DiscoveryURL   string   `json:"discoveryUrl,omitempty"`
	Audience       string   `json:"audience"`
	RequiredScopes []string `json:"requiredScopes,omitempty"`
	LoginScopes    []string `json:"loginScopes,omitempty"`
	RequiredRoles  []string `json:"requiredRoles,omitempty"`
}

// STACS3 describes an alternate location for assets in a share.
type STACS3 struct {
	EndpointURL string    `json:"endpointUrl"`
	Bucket      string    `json:"bucket"`
	Region      string    `json:"region,omitempty"`
	SigningID   string    `json:"signingId,omitempty"`
	Auth        *STACAuth `json:"auth,omitempty"`
}

// STACMetadata supplies presentation data for a share's STAC documents.
type STACMetadata struct {
	HTTPAuth *STACAuth `json:"httpAuth,omitempty"`
	S3       *STACS3   `json:"s3,omitempty"`
}

// CatalogAssetMapping maps a catalog URL prefix to a path inside one share.
type CatalogAssetMapping struct {
	From string `json:"from"`
	To   string `json:"to"`
}

// Link is the information needed to build a shareable link.
type Link struct {
	Hash          string                `json:"hash" storm:"id,index"`
	Path          string                `json:"path" storm:"index"`
	UserID        uint                  `json:"userID"`
	Expire        int64                 `json:"expire"`
	Description   string                `json:"description,omitempty"`
	CatalogURL    string                `json:"catalogURL,omitempty"`
	AssetMappings []CatalogAssetMapping `json:"assetMappings,omitempty"`
	STAC          *STACMetadata         `json:"stac,omitempty"`
	PasswordHash  string                `json:"password_hash,omitempty"`
	// Token is a random URL-safe value for later requests to a
	// password-protected share.
	Token string `json:"token,omitempty"`
}
