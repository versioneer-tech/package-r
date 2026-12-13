<template>
  <div
    class="file-view-status"
    :role="loading ? 'status' : error ? 'alert' : undefined"
  >
    <h2 class="message" :class="{ delayed: loading }">
      <div v-if="loading" class="spinner" aria-hidden="true">
        <div class="bounce1"></div>
        <div class="bounce2"></div>
        <div class="bounce3"></div>
      </div>
      <i v-else class="material-icons" aria-hidden="true">{{ icon }}</i>
      <span>{{ message }}</span>
    </h2>
    <p v-if="description" class="description">{{ description }}</p>
  </div>
</template>

<script setup lang="ts">
withDefaults(
  defineProps<{
    message: string;
    description?: string;
    icon?: string;
    loading?: boolean;
    error?: boolean;
  }>(),
  { icon: "info" }
);
</script>

<style scoped>
.file-view-status {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 0 1rem 1rem;
  text-align: center;
}
.description {
  max-width: 42rem;
  margin: 0 auto 1rem;
  line-height: 1.5;
  overflow-wrap: anywhere;
}
</style>
