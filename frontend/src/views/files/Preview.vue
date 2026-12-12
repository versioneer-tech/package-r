<template>
  <FileViewLayout
    id="previewer"
    :can-close="canClose"
    @close="close"
    @touchmove.prevent.stop
    @wheel.prevent.stop
    @mousemove="toggleNavigation"
    @touchstart="toggleNavigation"
  >
    <div
      v-if="isResizeEnabled && fileStore.req?.type === 'image'"
      class="image-toolbar"
    >
      <button
        type="button"
        class="button button--flat"
        :disabled="layoutStore.loading"
        :aria-pressed="fullSize"
        @click="toggleSize"
      >
        <i class="material-icons" aria-hidden="true">{{
          fullSize ? "photo_size_select_large" : "hd"
        }}</i>
        {{ $t(fullSize ? "buttons.previewSize" : "buttons.originalSize") }}
      </button>
    </div>
    <div class="preview-content">
      <div class="loading delayed" v-if="layoutStore.loading">
        <div class="spinner">
          <div class="bounce1"></div>
          <div class="bounce2"></div>
          <div class="bounce3"></div>
        </div>
      </div>
      <template v-else>
        <div :key="fileStore.req?.path" class="preview">
          <ExtendedImage v-if="fileStore.req?.type == 'image'" :src="raw" />
          <TiffRenderer
            v-else-if="fileStore.req?.type === 'tiff'"
            :url="fileStore.req?.presignedURL"
          />
          <audio
            v-else-if="fileStore.req?.type == 'audio'"
            ref="player"
            :src="raw"
            controls
            :autoplay="autoPlay"
            @play="autoPlay = true"
          ></audio>
          <VideoPlayer
            v-else-if="fileStore.req?.type == 'video'"
            ref="player"
            :source="raw"
            :options="videoOptions"
          >
          </VideoPlayer>
          <object v-else-if="isPdf" class="pdf" :data="raw"></object>
        </div>
      </template>

      <button
        class="preview-previous"
        @click="prev"
        @mouseover="hoverNav = true"
        @mouseleave="hoverNav = false"
        :class="{ hidden: !hasPrevious || !showNav }"
        :aria-label="$t('buttons.previous')"
        :title="$t('buttons.previous')"
      >
        <i class="material-icons">chevron_left</i>
      </button>
      <button
        class="preview-next"
        @click="next"
        @mouseover="hoverNav = true"
        @mouseleave="hoverNav = false"
        :class="{ hidden: !hasNext || !showNav }"
        :aria-label="$t('buttons.next')"
        :title="$t('buttons.next')"
      >
        <i class="material-icons">chevron_right</i>
      </button>
    </div>
  </FileViewLayout>
</template>

<script setup lang="ts">
import { useBrowserStore } from "@/stores/browser";
import { useFileStore } from "@/stores/file";
import { useLayoutStore } from "@/stores/layout";

import { browser as api } from "@/api";
import { resizePreview } from "@/utils/constants";
import url from "@/utils/url";
import { throttle } from "lodash-es";
import FileViewLayout from "@/components/files/FileViewLayout.vue";
import ExtendedImage from "@/components/files/ExtendedImage.vue";
import TiffRenderer from "@/renderers/TiffRenderer.vue";
import VideoPlayer from "@/components/files/VideoPlayer.vue";
import { computed, inject, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";

const mediaTypes: ResourceType[] = ["image", "tiff", "video", "audio", "pdf"];

const previousLink = ref<string>("");
const nextLink = ref<string>("");
const listing = ref<ResourceItem[] | null>(null);
const fullSize = ref<boolean>(false);
const showNav = ref<boolean>(true);
const navTimeout = ref<null | number>(null);
const hoverNav = ref<boolean>(false);
const autoPlay = ref<boolean>(false);
const player = ref<HTMLVideoElement | HTMLAudioElement | null>(null);

const $showError = inject<IToastError>("$showError")!;

const browserStore = useBrowserStore();
const fileStore = useFileStore();
const layoutStore = useLayoutStore();

const route = useRoute();
const router = useRouter();

const hasPrevious = computed(() => previousLink.value !== "");

const hasNext = computed(() => nextLink.value !== "");

const canClose = computed(
  () =>
    !browserStore.readOnly ||
    route.path.replace(/\/$/, "") !== browserStore.basePath
);

const downloadUrl = computed(() =>
  fileStore.req ? api.getDownloadURL(fileStore.req, true) : ""
);

const raw = computed(() => {
  if (fileStore.req?.type === "image" && !fullSize.value) {
    return api.getPreviewURL(fileStore.req, "big");
  }

  return downloadUrl.value;
});

const isPdf = computed(() => fileStore.req?.type === "pdf");

const isResizeEnabled = computed(() => resizePreview);

const videoOptions = computed(() => {
  return { autoplay: autoPlay.value };
});

watch(
  () => fileStore.req?.path,
  () => {
    if (!fileStore.req || fileStore.req.isDir) return;
    fullSize.value = false;
    updatePreview();
    toggleNavigation();
  }
);

onMounted(() => {
  window.addEventListener("keydown", key);
  if (fileStore.oldReq?.isDir) {
    listing.value = fileStore.oldReq.items;
  }
  updatePreview();
});

onBeforeUnmount(() => {
  window.removeEventListener("keydown", key);
  toggleNavigation.cancel();
  if (navTimeout.value) clearTimeout(navTimeout.value);
});

const prev = () => {
  hoverNav.value = false;
  router.replace({ path: previousLink.value });
};

const next = () => {
  hoverNav.value = false;
  router.replace({ path: nextLink.value });
};

const key = (event: KeyboardEvent) => {
  if (layoutStore.currentPrompt !== null) {
    return;
  }
  if (event.which === 13 || event.which === 39) {
    // right arrow
    if (hasNext.value) next();
  } else if (event.which === 37) {
    // left arrow
    if (hasPrevious.value) prev();
  } else if (event.which === 27) {
    // esc
    close();
  }
};
const updatePreview = async () => {
  if (player.value && player.value.paused && !player.value.ended) {
    autoPlay.value = false;
  }

  if (!listing.value && canClose.value) {
    try {
      const path = url.removeLastDir(route.path);
      const res = await api.fetch(path);
      listing.value = res.items;
    } catch (e: any) {
      $showError(e);
    }
  }

  previousLink.value = "";
  nextLink.value = "";
  if (listing.value) {
    for (let i = 0; i < listing.value.length; i++) {
      if (listing.value[i].name !== fileStore.req?.name) {
        continue;
      }

      for (let j = i - 1; j >= 0; j--) {
        if (mediaTypes.includes(listing.value[j].type)) {
          previousLink.value = listing.value[j].url;
          break;
        }
      }
      for (let j = i + 1; j < listing.value.length; j++) {
        if (mediaTypes.includes(listing.value[j].type)) {
          nextLink.value = listing.value[j].url;
          break;
        }
      }

      return;
    }
  }
};

const toggleSize = () => (fullSize.value = !fullSize.value);

const toggleNavigation = throttle(function () {
  showNav.value = true;

  if (navTimeout.value) {
    clearTimeout(navTimeout.value);
  }

  navTimeout.value = window.setTimeout(() => {
    showNav.value = hoverNav.value;
    navTimeout.value = null;
  }, 1500);
}, 500);

const close = () => {
  if (!canClose.value) return;

  fileStore.updateRequest(null);

  const uri = url.removeLastDir(route.path) + "/";
  router.push({ path: uri });
};
</script>
