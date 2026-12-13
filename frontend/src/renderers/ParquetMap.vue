<template>
  <div class="parquet-map">
    <FileViewStatus
      v-if="failed"
      error
      icon="error_outline"
      :message="t('files.parquetMapFailed')"
    />
    <div
      v-else
      ref="container"
      class="map"
      :aria-label="t('files.parquetMap')"
    ></div>
    <p v-if="selectedRow !== null" class="selection">
      {{ t("files.parquetSelectedRow", { row: selectedRow }) }}
      <button
        type="button"
        class="button button--flat"
        @click="emit('selectRow', selectedRow)"
      >
        {{ t("files.parquetShowRow") }}
      </button>
    </p>
  </div>
</template>

<script setup lang="ts">
import {
  Map,
  NavigationControl,
  LngLatBounds,
  setWorkerUrl,
} from "maplibre-gl";
import mapWorkerURL from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "maplibre-gl/dist/maplibre-gl.css";
import type { FeatureCollection, Geometry, Position } from "geojson";
import { onBeforeUnmount, onMounted, ref } from "vue";
import { useI18n } from "vue-i18n";
import FileViewStatus from "@/components/files/FileViewStatus.vue";

const props = defineProps<{
  data: FeatureCollection<Geometry, { row: number }>;
}>();
const emit = defineEmits<{ selectRow: [row: number] }>();
const { t } = useI18n();
const container = ref<HTMLDivElement>();
const failed = ref(false);
const selectedRow = ref<number | null>(null);
let map: Map | undefined;
let observer: ResizeObserver | undefined;

function extend(bounds: LngLatBounds, geometry: Geometry) {
  if (geometry.type === "GeometryCollection") {
    geometry.geometries.forEach((child) => extend(bounds, child));
    return;
  }
  function visit(value: unknown) {
    if (!Array.isArray(value)) return;
    if (typeof value[0] === "number") {
      const position = value as Position;
      bounds.extend([position[0], position[1]]);
    } else value.forEach(visit);
  }
  visit(geometry.coordinates);
}

onMounted(() => {
  if (!container.value) return;
  try {
    setWorkerUrl(mapWorkerURL);
    const background = getComputedStyle(container.value)
      .getPropertyValue("--surfaceSecondary")
      .trim();
    map = new Map({
      container: container.value,
      style: {
        version: 8,
        sources: {},
        layers: [
          {
            id: "background",
            type: "background",
            paint: { "background-color": background || "#e9eef2" },
          },
        ],
      },
      attributionControl: false,
      renderWorldCopies: false,
      dragRotate: false,
      pitchWithRotate: false,
      maxZoom: 18,
    });
    map.addControl(new NavigationControl({ showCompass: false }));
    map.on("load", () => {
      if (!map) return;
      map.addSource("sample", { type: "geojson", data: props.data });
      map.addLayer({
        id: "areas",
        type: "fill",
        source: "sample",
        filter: ["==", ["geometry-type"], "Polygon"],
        paint: { "fill-color": "#2196f3", "fill-opacity": 0.4 },
      });
      map.addLayer({
        id: "lines",
        type: "line",
        source: "sample",
        filter: ["!=", ["geometry-type"], "Point"],
        paint: { "line-color": "#1565c0", "line-width": 2 },
      });
      map.addLayer({
        id: "points",
        type: "circle",
        source: "sample",
        filter: ["==", ["geometry-type"], "Point"],
        paint: {
          "circle-color": "#1565c0",
          "circle-radius": 5,
          "circle-stroke-color": "#ffffff",
          "circle-stroke-width": 1,
        },
      });
      const bounds = new LngLatBounds();
      props.data.features.forEach((feature) =>
        extend(bounds, feature.geometry)
      );
      if (!bounds.isEmpty())
        map.fitBounds(bounds, { padding: 48, maxZoom: 15, duration: 0 });
      map.on("click", (event) => {
        const feature = map?.queryRenderedFeatures(event.point, {
          layers: ["points", "lines", "areas"],
        })[0];
        selectedRow.value = feature ? Number(feature.properties.row) : null;
      });
    });
    map.on("error", () => {
      failed.value = true;
    });
    observer = new ResizeObserver(() => map?.resize());
    observer.observe(container.value);
  } catch {
    failed.value = true;
  }
});

onBeforeUnmount(() => {
  observer?.disconnect();
  map?.remove();
});
</script>

<style scoped>
.parquet-map {
  position: relative;
  min-height: 24rem;
  height: 100%;
}
.map {
  min-height: 24rem;
  height: 100%;
}
.selection {
  position: absolute;
  bottom: 1rem;
  left: 1rem;
  margin: 0;
  padding: 0.6rem;
  background: var(--surfacePrimary);
  border-radius: 4px;
  box-shadow: 0 0 5px var(--divider);
}
button {
  margin-left: 0.5rem;
}
:deep(.maplibregl-ctrl-group) {
  background: var(--surfacePrimary);
  box-shadow: 0 0 5px var(--divider);
}
:deep(.maplibregl-ctrl-group button + button) {
  border-top: 1px solid var(--borderPrimary);
}
:deep(.maplibregl-ctrl-group button:hover) {
  background: var(--hover);
}
:global(.dark .parquet-map .maplibregl-ctrl-icon) {
  filter: invert(1);
}
</style>
