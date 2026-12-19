package catalog

import (
	"time"

	"github.com/versioneer-tech/package-r/share"
)

type collectionSummary struct {
	version      string
	bbox         []float64
	earliest     time.Time
	latest       time.Time
	license      string
	seenRow      bool
	mixedLicense bool
	licenseLinks []map[string]interface{}
	seenLinks    map[string]bool
}

func (s *collectionSummary) add(item map[string]interface{}) {
	if s.version == "" {
		s.version, _ = item["stac_version"].(string)
	}
	if bbox, ok := numericBBox(item["bbox"]); ok {
		if s.bbox == nil {
			s.bbox = bbox
		} else {
			s.bbox[0] = min(s.bbox[0], bbox[0])
			s.bbox[1] = min(s.bbox[1], bbox[1])
			s.bbox[2] = max(s.bbox[2], bbox[2])
			s.bbox[3] = max(s.bbox[3], bbox[3])
		}
	}
	properties, _ := item["properties"].(map[string]interface{})
	for _, key := range []string{"datetime", "start_datetime", "end_datetime"} {
		value, ok := catalogTime(properties[key])
		if !ok {
			continue
		}
		if s.earliest.IsZero() || value.Before(s.earliest) {
			s.earliest = value
		}
		if s.latest.IsZero() || value.After(s.latest) {
			s.latest = value
		}
	}
	s.addLicense(properties, itemLinks(item))
}

func (s *collectionSummary) addLicense(properties map[string]interface{}, links []map[string]interface{}) {
	license, _ := properties["license"].(string)
	if s.seenRow {
		s.mixedLicense = s.mixedLicense || license != s.license
	} else {
		s.license, s.seenRow = license, true
	}
	for _, link := range links {
		href, _ := link["href"].(string)
		if link["rel"] != "license" || href == "" || s.seenLinks[href] {
			continue
		}
		if s.seenLinks == nil {
			s.seenLinks = make(map[string]bool)
		}
		s.seenLinks[href] = true
		s.licenseLinks = append(s.licenseLinks, link)
	}
}

func (s *collectionSummary) document(id, href, description string, metadata *share.STACMetadata, assetsURL, catalogPath string) map[string]interface{} {
	version := s.version
	if version == "" {
		version = defaultSTACVersion
	}
	bbox := s.bbox
	if bbox == nil {
		bbox = []float64{-180, -90, 180, 90}
	}
	interval := [2]interface{}{}
	if !s.earliest.IsZero() {
		interval[0], interval[1] = s.earliest.Format(time.RFC3339Nano), s.latest.Format(time.RFC3339Nano)
	}
	license := s.license
	if s.mixedLicense || license == "" || license == "various" || license == "proprietary" {
		license = "other"
	}
	if description == "" {
		description = "STAC catalog for the " + id + " share."
	}
	title := id
	if metadata != nil && metadata.Title != "" {
		title = metadata.Title
	}
	links := make([]map[string]interface{}, 0, 1+len(s.licenseLinks))
	links = append(links, catalogLink("self", href, "application/json", metadata))
	links = append(links, s.licenseLinks...)
	collection := map[string]interface{}{
		"type": "Collection", "stac_version": version, "id": id, "title": title,
		"description": description, "license": license, "links": links,
		"extent": map[string]interface{}{
			"spatial":  map[string]interface{}{"bbox": [][]float64{bbox}},
			"temporal": map[string]interface{}{"interval": [][]interface{}{interval[:]}},
		},
	}
	addCollectionSTACMetadata(collection, metadata, assetsURL, catalogPath)
	return collection
}

// CollectionFromItems derives Collection metadata from a set of STAC Items.
func CollectionFromItems(id, selfHref, description string, result map[string]interface{}, metadata *share.STACMetadata, assetsURL, catalogPath string) map[string]interface{} {
	var summary collectionSummary
	summary.version, _ = result["stac_version"].(string)
	for _, item := range collectionItems(result) {
		summary.add(item)
	}
	return summary.document(id, selfHref, description, metadata, assetsURL, catalogPath)
}
