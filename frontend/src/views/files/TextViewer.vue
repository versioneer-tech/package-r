<template>
  <FileViewLayout
    id="text-viewer-container"
    :can-close="canClose"
    @close="close"
  >
    <section
      v-if="isMarkdown"
      class="md_preview markdown-viewer"
      data-testid="markdown-viewer"
      tabindex="0"
      v-html="renderedMarkdown"
    ></section>
    <pre v-else data-testid="text-viewer" tabindex="0">{{ textContent }}</pre>
  </FileViewLayout>
</template>

<script setup lang="ts">
import FileViewLayout from "@/components/files/FileViewLayout.vue";
import { useBrowserStore } from "@/stores/browser";
import { useFileStore } from "@/stores/file";
import url from "@/utils/url";
import DOMPurify from "dompurify";
import { marked } from "marked";
import { computed } from "vue";
import { useRoute, useRouter } from "vue-router";

const browserStore = useBrowserStore();
const fileStore = useFileStore();
const route = useRoute();
const router = useRouter();

const content = computed(() => fileStore.req?.content ?? "");
const extension = computed(() => fileStore.req?.extension.toLowerCase() ?? "");
const isMarkdown = computed(() =>
  [".md", ".markdown"].includes(extension.value)
);
const isJson = computed(() => extension.value === ".json");

const renderedMarkdown = computed(() =>
  DOMPurify.sanitize(marked.parse(content.value, { async: false }), {
    USE_PROFILES: { html: true },
  })
);

const textContent = computed(() => {
  if (!isJson.value) return content.value;

  try {
    return JSON.stringify(JSON.parse(content.value), null, 2);
  } catch {
    return content.value;
  }
});

const canClose = computed(
  () =>
    !browserStore.readOnly ||
    route.path.replace(/\/$/, "") !== browserStore.basePath
);

const close = () => {
  if (!canClose.value) return;

  fileStore.updateRequest(null);
  router.push({ path: url.removeLastDir(route.path) + "/" });
};
</script>

<style scoped>
pre {
  box-sizing: border-box;
  flex: 1;
  width: 100%;
  min-height: 0;
  margin: 0;
  padding: 1rem;
  overflow: auto;
  color: var(--textPrimary);
  background: var(--background);
  font-family: monospace;
  font-size: 0.875rem;
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.markdown-viewer {
  box-sizing: border-box;
  flex: 1;
  width: 100%;
  min-height: 0;
  max-height: none;
  border: 0;
  margin: 0;
  overflow: auto;
  color: var(--textPrimary);
  background: var(--background);
}
</style>
