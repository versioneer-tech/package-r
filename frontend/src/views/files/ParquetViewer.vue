<template>
  <FileViewLayout id="parquet-viewer" :can-close="canClose" @close="close">
    <div class="toolbar">
      <div class="tabs" role="tablist" :aria-label="t('files.parquetViews')">
        <button
          v-for="view in views"
          :id="`parquet-tab-${view}`"
          :key="view"
          type="button"
          class="button button--flat"
          role="tab"
          :aria-selected="tab === view"
          :aria-controls="`parquet-panel-${view}`"
          @click="tab = view"
        >
          {{ t(`files.parquet${view}`) }}
        </button>
      </div>
      <span data-testid="parquet-transfer" aria-live="polite">{{
        transfer
      }}</span>
    </div>
    <FileViewStatus
      v-if="error && !summary"
      error
      :icon="errorIcon"
      :message="t('files.noPreview')"
      :description="t(`files.parquetErrors.${error}`)"
    />
    <FileViewStatus
      v-else-if="!summary && busy"
      loading
      :message="t('files.loading')"
    />
    <template v-if="summary">
      <section
        v-if="tab === 'Data'"
        id="parquet-panel-Data"
        role="tabpanel"
        aria-labelledby="parquet-tab-Data"
      >
        <div class="data-controls">
          <details class="columns">
            <summary class="button button--flat">
              {{ t("files.parquetColumns", { count: selectedColumns.length }) }}
            </summary>
            <div class="column-options">
              <p>{{ t("files.parquetColumnLimit") }}</p>
              <label v-for="column in summary.columns" :key="column.name">
                <input
                  v-model="selectedColumns"
                  type="checkbox"
                  :value="column.name"
                  :disabled="
                    selectedColumns.length >= 32 &&
                    !selectedColumns.includes(column.name)
                  "
                />
                {{ column.name }}
              </label>
            </div>
          </details>
          <nav :aria-label="t('files.parquetPages')">
            <button
              type="button"
              class="button button--flat"
              :disabled="page === 1 || busy"
              @click="page--"
            >
              {{ t("buttons.previous") }}
            </button>
            <label
              >{{ t("files.parquetPage") }}
              <input
                class="input"
                :value="page"
                type="number"
                min="1"
                :max="pageCount"
                :disabled="busy"
                @change="
                  goToPage(($event.target as HTMLInputElement).valueAsNumber)
                "
              />
              / {{ pageCount.toLocaleString() }}
            </label>
            <button
              type="button"
              class="button button--flat"
              :disabled="page >= pageCount || busy"
              @click="page++"
            >
              {{ t("buttons.next") }}
            </button>
          </nav>
          <span>{{
            t("files.parquetRows", { count: summary.rows.toLocaleString() })
          }}</span>
        </div>
        <FileViewStatus
          v-if="error"
          error
          :icon="errorIcon"
          :message="t('files.noPreview')"
          :description="t(`files.parquetErrors.${error}`)"
        />
        <FileViewStatus
          v-else-if="busy"
          loading
          :message="t('files.loading')"
        />
        <FileViewStatus
          v-else-if="!selectedColumns.length"
          icon="view_column"
          :message="t('files.parquetSelectColumns')"
        />
        <FileViewStatus
          v-else-if="!rows.length"
          icon="sentiment_dissatisfied"
          :message="t('files.parquetEmpty')"
        />
        <div
          v-else
          class="table-scroll"
          tabindex="0"
          :aria-label="t('files.parquetData')"
        >
          <table>
            <thead>
              <tr>
                <th scope="col">#</th>
                <th v-for="column in selectedColumns" :key="column" scope="col">
                  {{ column }}
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(row, index) in rows" :key="index">
                <th scope="row">
                  {{
                    (
                      (page - 1) * PARQUET_PAGE_SIZE +
                      index +
                      1
                    ).toLocaleString()
                  }}
                </th>
                <td v-for="(cell, column) in row" :key="column">
                  <details v-if="cell.detail">
                    <summary>{{ cell.text }}</summary>
                    <pre>{{ cell.detail }}</pre>
                  </details>
                  <span v-else>{{ cell.text }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section
        v-else-if="tab === 'Metadata'"
        id="parquet-panel-Metadata"
        role="tabpanel"
        aria-labelledby="parquet-tab-Metadata"
        class="metadata"
      >
        <dl>
          <dt>{{ t("files.parquetRowGroups") }}</dt>
          <dd>{{ summary.rowGroups.toLocaleString() }}</dd>
          <dt>{{ t("files.parquetCompression") }}</dt>
          <dd>{{ summary.compression.join(", ") || "—" }}</dd>
          <dt>{{ t("files.parquetWriter") }}</dt>
          <dd>{{ summary.writer }}</dd>
        </dl>
        <table>
          <thead>
            <tr>
              <th>{{ t("files.name") }}</th>
              <th>{{ t("files.parquetType") }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="column in summary.columns" :key="column.name">
              <td>{{ column.name }}</td>
              <td>
                <pre>{{ column.type }}</pre>
              </td>
            </tr>
          </tbody>
        </table>
        <details>
          <summary>{{ t("files.parquetSchema") }}</summary>
          <pre>{{ summary.schema }}</pre>
        </details>
        <details>
          <summary>{{ t("files.parquetFileMetadata") }}</summary>
          <pre>{{ summary.metadata }}</pre>
        </details>
        <details>
          <summary>{{ t("files.parquetRowGroupMetadata") }}</summary>
          <pre>{{ summary.rowGroupMetadata }}</pre>
        </details>
      </section>
      <section
        v-else
        id="parquet-panel-Map"
        role="tabpanel"
        aria-labelledby="parquet-tab-Map"
        class="map-panel"
      >
        <div class="data-controls">
          <label
            >{{ t("files.parquetGeometry") }}
            <select v-model="geometryColumn" class="input">
              <option
                v-for="column in summary.geometryColumns"
                :key="column.name"
                :value="column.name"
              >
                {{ column.name }}
              </option>
            </select>
          </label>
          <span v-if="geometry"
            >{{ geometry.encoding }} · {{ geometry.crs }}</span
          >
        </div>
        <FileViewStatus
          v-if="!geometry?.mapSupported"
          :message="t('files.parquetMapFailed')"
          :description="t('files.parquetMapUnsupported')"
        />
        <FileViewStatus
          v-else-if="error"
          error
          :icon="errorIcon"
          :message="t('files.parquetMapFailed')"
          :description="t(`files.parquetErrors.${error}`)"
        />
        <FileViewStatus
          v-else-if="busy"
          loading
          :message="t('files.loading')"
        />
        <template v-else-if="mapSample">
          <p class="sample-note">
            {{
              t("files.parquetSample", {
                sampled: mapSample.sampled.toLocaleString(),
                shown: mapSample.data.features.length.toLocaleString(),
              })
            }}
            <span v-if="mapSample.omitted">{{
              t("files.parquetOmitted", { count: mapSample.omitted })
            }}</span>
          </p>
          <ParquetMap
            v-if="mapSample.data.features.length"
            :key="geometryColumn"
            :data="mapSample.data"
            @select-row="showRow"
          />
        </template>
      </section>
    </template>
  </FileViewLayout>
</template>

<script setup lang="ts">
import {
  computed,
  defineAsyncComponent,
  onBeforeUnmount,
  ref,
  watch,
} from "vue";
import { useI18n } from "vue-i18n";
import { useRoute, useRouter } from "vue-router";
import { filesize } from "filesize";
import FileViewLayout from "@/components/files/FileViewLayout.vue";
import FileViewStatus from "@/components/files/FileViewStatus.vue";
import { browser as api } from "@/api";
import { StatusError } from "@/api/utils";
import { useBrowserStore } from "@/stores/browser";
import { useFileStore } from "@/stores/file";
import paths from "@/utils/url";
import {
  PARQUET_PAGE_SIZE,
  type ParquetCell,
  type ParquetErrorCode,
  type ParquetSummary,
  type ParquetWorkerRequest,
  type ParquetWorkerResponse,
} from "@/utils/parquetPreview";

const ParquetMap = defineAsyncComponent(
  () => import("@/renderers/ParquetMap.vue")
);
const props = defineProps<{ url?: string }>();
const { t } = useI18n();
const fileStore = useFileStore();
const browserStore = useBrowserStore();
const route = useRoute();
const router = useRouter();
const tab = ref<"Data" | "Metadata" | "Map">("Data");
const summary = ref<ParquetSummary>();
const selectedColumns = ref<string[]>([]);
const rows = ref<ParquetCell[][]>([]);
const page = ref(1);
const geometryColumn = ref("");
const mapSample = ref<Extract<ParquetWorkerResponse, { type: "map" }>>();
const busy = ref(false);
const error = ref<ParquetErrorCode>();
const errorIcon = computed(() => {
  if (error.value === "network") return "cloud_off";
  if (error.value === "access") return "error";
  if (error.value === "range") return "error_outline";
  return "info";
});
const downloaded = ref(0);
let worker: Worker | undefined;
let requestId = 0;
let session = 0;

const views = computed(() =>
  summary.value?.geometryColumns.length
    ? (["Data", "Metadata", "Map"] as const)
    : (["Data", "Metadata"] as const)
);
const pageCount = computed(() =>
  Math.max(1, Math.ceil((summary.value?.rows ?? 0) / PARQUET_PAGE_SIZE))
);
const geometry = computed(() =>
  summary.value?.geometryColumns.find(
    (column) => column.name === geometryColumn.value
  )
);
const canClose = computed(
  () =>
    !browserStore.readOnly ||
    route.path.replace(/\/$/, "") !== browserStore.basePath
);
const transfer = computed(() =>
  t("files.previewTransfer", {
    downloaded: filesize(downloaded.value),
    total: filesize(fileStore.req?.size ?? 0),
  })
);

function close() {
  fileStore.updateRequest(null);
  router.push({ path: paths.removeLastDir(route.path) + "/" });
}

function goToPage(value: number) {
  page.value = Number.isFinite(value)
    ? Math.min(pageCount.value, Math.max(1, Math.floor(value)))
    : 1;
}

function showRow(row: number) {
  goToPage(Math.floor((row - 1) / PARQUET_PAGE_SIZE) + 1);
  tab.value = "Data";
}

function send(request: ParquetWorkerRequest) {
  error.value = undefined;
  busy.value = true;
  worker?.postMessage(request);
}

function load() {
  if (!summary.value || !worker) return;
  if (tab.value === "Data") {
    rows.value = [];
    if (!selectedColumns.value.length) {
      worker.postMessage({ type: "cancel", id: ++requestId });
      busy.value = false;
      error.value = undefined;
      return;
    }
    send({
      type: "rows",
      id: ++requestId,
      start: (page.value - 1) * PARQUET_PAGE_SIZE,
      columns: [...selectedColumns.value],
    });
  } else if (tab.value === "Map" && geometry.value?.mapSupported) {
    mapSample.value = undefined;
    send({ type: "map", id: ++requestId, column: geometryColumn.value });
  } else {
    worker.postMessage({ type: "cancel", id: ++requestId });
    busy.value = false;
    error.value = undefined;
  }
}

async function start(refresh = false) {
  const current = ++session;
  worker?.terminate();
  worker = undefined;
  summary.value = undefined;
  rows.value = [];
  mapSample.value = undefined;
  error.value = undefined;
  downloaded.value = 0;
  page.value = 1;
  tab.value = "Data";
  busy.value = true;
  const resource = fileStore.req;
  if (!resource) return;
  try {
    const objectURL = refresh
      ? await api.presign(resource.url.split("?")[0])
      : props.url;
    if (current !== session) return;
    if (!objectURL) {
      error.value = "access";
      busy.value = false;
      return;
    }
    worker = new Worker(
      new URL("../../workers/parquet.worker.ts", import.meta.url),
      { type: "module" }
    );
    worker.onmessage = (event: MessageEvent<ParquetWorkerResponse>) => {
      if (current !== session) return;
      const message = event.data;
      if (message.type === "progress") {
        downloaded.value = message.bytes;
        return;
      }
      if (message.id !== requestId) return;
      busy.value = false;
      if (message.type === "ready") {
        summary.value = message.summary;
        selectedColumns.value = message.summary.columns
          .slice(0, 8)
          .map((column) => column.name);
        geometryColumn.value =
          message.summary.primaryGeometry ??
          message.summary.geometryColumns[0]?.name ??
          "";
      } else if (message.type === "rows") rows.value = message.rows;
      else if (message.type === "map") mapSample.value = message;
      else if (message.code === "access" && !refresh) void start(true);
      else error.value = message.code;
    };
    worker.onerror = (event) => {
      event.preventDefault();
      if (current !== session) return;
      busy.value = false;
      error.value = "format";
    };
    send({
      type: "open",
      id: ++requestId,
      url: objectURL,
      size: resource.size,
    });
  } catch (failure) {
    if (current === session) {
      error.value =
        failure instanceof StatusError &&
        (failure.status === 401 || failure.status === 403)
          ? "access"
          : "network";
      busy.value = false;
    }
  }
}

watch([tab, page, selectedColumns, geometryColumn], load, { deep: true });
watch(
  () => [props.url, fileStore.req?.path, fileStore.req?.size],
  () => {
    void start();
  },
  { immediate: true }
);
onBeforeUnmount(() => {
  session++;
  worker?.terminate();
});
</script>

<style scoped>
.toolbar,
.data-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 1rem;
  padding: 0.75rem 1rem;
}
.toolbar {
  justify-content: space-between;
  background: var(--surfacePrimary);
  border-bottom: 1px solid var(--divider);
}
.tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 0.25rem;
}
.toolbar [aria-selected="true"] {
  color: var(--blue);
  box-shadow: inset 0 -2px 0 var(--blue);
}
section {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
nav {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
nav input {
  width: 5rem;
}
.columns {
  position: relative;
}
.column-options {
  position: absolute;
  top: 100%;
  left: 0;
  z-index: 2;
  min-width: 16rem;
  max-height: 20rem;
  overflow: auto;
  padding: 0.75rem;
  background: var(--surfacePrimary);
  border: 1px solid var(--borderSecondary);
  border-radius: 4px;
  box-shadow: 0 2px 6px var(--borderSecondary);
}
.column-options label {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.2rem;
}
.column-options p {
  margin-top: 0;
}
.table-scroll {
  flex: 1;
  min-height: 0;
  overflow: auto;
}
.table-scroll table {
  width: max-content;
  min-width: 100%;
}
.table-scroll td {
  min-width: 8rem;
}
table {
  border-collapse: collapse;
  width: 100%;
  text-align: left;
  font-size: 0.875rem;
}
th,
td {
  padding: 0.6rem 0.75rem;
  border-bottom: 1px solid var(--borderSecondary);
  vertical-align: top;
}
thead th {
  position: sticky;
  top: 0;
  z-index: 1;
  background: var(--surfacePrimary);
  white-space: nowrap;
}
td {
  max-width: 28rem;
  overflow-wrap: anywhere;
}
tbody tr:hover {
  background: var(--hover);
}
td pre {
  max-width: 32rem;
  max-height: 15rem;
  overflow: auto;
}
pre {
  margin: 0.5rem 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.metadata {
  overflow: auto;
  padding: 1rem;
}
.metadata details {
  margin-top: 1rem;
}
dl {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 0.5rem 1rem;
}
dd {
  margin: 0;
}
.sample-note {
  padding: 0.5rem 1rem;
}
.map-panel {
  overflow: auto;
}
.map-panel :deep(.parquet-map) {
  flex: 1;
}
@media (max-width: 600px) {
  .toolbar,
  .data-controls {
    gap: 0.5rem;
    padding: 0.5rem;
  }
  nav {
    flex-wrap: wrap;
  }
}
</style>
