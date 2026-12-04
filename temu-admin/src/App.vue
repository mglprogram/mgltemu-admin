<template>
  <el-config-provider :locale="locale" :size="size">
    <el-watermark
      :font="{ color: fontColor }"
      :content="showWatermark ? watermarkContent : ''"
      :z-index="9999"
      class="wh-full"
    >
      <router-view />
    </el-watermark>
  </el-config-provider>
</template>

<script setup lang="ts">
import { useAppStore, useSettingsStore } from "@/stores";
import { appConfig } from "@/settings";
import { ThemeMode, ComponentSize } from "@/enums";
import { useDataVersionCheck } from "@/composables/useDataVersionCheck";

const appStore = useAppStore();
const settingsStore = useSettingsStore();

const locale = computed(() => appStore.locale);
const size = computed(() => appStore.size as ComponentSize);
const showWatermark = computed(() => settingsStore.showWatermark);
const watermarkContent = appConfig.name;

// 明亮/暗黑主题水印字体颜色适配
const fontColor = computed(() => {
  return settingsStore.resolvedTheme === ThemeMode.DARK
    ? "rgba(255, 255, 255, .15)"
    : "rgba(0, 0, 0, .15)";
});

// 数据更新提醒（2026-12-04 用户口径）：**只提醒本页真正用到的数据变了**。
// 原来的 useVersionCheck 盯的是构建时间戳 version.json —— 一次构建所有页面都弹，
// 而日常刷新多是 --data-only（只换 JSON 不重建前端），它又几乎不响，两头都不对。
// 现在按路由声明数据文件，轮询 data/_meta.json 的指纹逐个比对。
// ⚠ useDataVersionCheck 内部 watch 的是 `() => route.path`，所以这里是响应式的，
//   换页面会自动切到新页面的数据清单，不用重建轮询。
if (!import.meta.env.DEV) {
  useDataVersionCheck();
}
</script>
