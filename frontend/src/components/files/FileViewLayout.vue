<template>
  <div class="file-view-layout">
    <HeaderBar>
      <Action
        v-if="canClose"
        icon="close"
        :label="t('buttons.close')"
        @action="$emit('close')"
      />
      <title>{{ fileStore.req?.name ?? "" }}</title>
      <slot name="actions" />
    </HeaderBar>
    <Breadcrumbs :base="browserStore.basePath" noLink />
    <slot />
  </div>
</template>

<script setup lang="ts">
import Action from "@/components/header/Action.vue";
import HeaderBar from "@/components/header/HeaderBar.vue";
import Breadcrumbs from "@/components/Breadcrumbs.vue";
import { useBrowserStore } from "@/stores/browser";
import { useFileStore } from "@/stores/file";
import { useI18n } from "vue-i18n";

defineProps<{ canClose: boolean }>();
defineEmits<{ close: [] }>();

const browserStore = useBrowserStore();
const fileStore = useFileStore();
const { t } = useI18n();
</script>

<style scoped>
.file-view-layout {
  position: fixed;
  inset: 0;
  z-index: 9998;
  display: flex;
  flex-direction: column;
  padding-top: 4em;
  overflow: hidden;
  color: var(--textSecondary);
  background: var(--background);
}

.file-view-layout :deep(.breadcrumbs) {
  flex-shrink: 0;
  height: 2.3em;
  padding: 0 1em;
}
</style>
