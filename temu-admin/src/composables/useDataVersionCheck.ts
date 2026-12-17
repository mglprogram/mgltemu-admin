/**
 * 数据版本检查：**只在本页用到的数据真变了**的时候才提示刷新。
 *
 * 为什么重写（用户 2026-12-04 口径）：
 *   「不要其中一个面板数据更新了，所有页面都提醒刷新面板，只针对真正更新了数据的页面弹出提醒。」
 *
 * 原来 view 的是 `version.json` —— 那是**构建时间戳**，只在 `pnpm build` 时变化。
 * 实际运维里绝大多数刷新是 `--data-only`（只换 JSON、不重构建前端），
 * 所以 version.json 几乎不动；可一旦真构建一次，**所有已打开的页面**都会弹
 * 「发现新版本」，哪怕它看的那份数据根本没变。
 *
 * 现在的判据：给每个页面声明它关心的数据文件（`dataVersion.ts`），
 * 这里轮询 `data/_meta.json`（发布时生成，记录每个 JSON 内容的指纹 + 更新时间），
 * 只有**本页用到的文件** 指纹变了才提示 —— 货件跟踪更新时，库存跟踪页不会响。
 *
 * 静态部署没法主动推，所以是"轮询 + 切回标签页立即查"；间隔默认 2 分钟。
 */
import { ElNotification } from "element-plus";
import { onMounted, onUnmounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { dataFilesOf } from "@/composables/dataVersion";

/** `data/_meta.json` 的结构（publish_admin 生成） */
interface DataMeta {
  generatedAt?: string;
  files?: Record<string, { sha1?: string; bytes?: number; mtime?: string }>;
}

const META_URL = `${import.meta.env.BASE_URL}data/_meta.json`;

let metaCache: DataMeta | null = null;
/** 上一次看到的本页文件指纹（首次取到只记下来，不提示） */
const seen = new Map<string, string>();

async function fetchMeta(): Promise<DataMeta | null> {
  try {
    // 时间戳 + no-cache：绕过 CDN 与其他层级的缓存
    const res = await fetch(`${META_URL}?t=${Date.now()}`, { cache: "no-cache" });
    if (!res.ok) return null;
    const data = (await res.json()) as DataMeta;
    metaCache = data;
    return data;
  } catch {
    return null;
  }
}

/**
 * 本页关心的文件指纹串；任一文件缺失记为空
 */
function signatureOf(meta: DataMeta | null, files: string[]): string {
  if (!meta?.files) return "";
  return files.map((f) => `${f}:${meta.files?.[f]?.sha1 || "-"}`).join("|");
}

/**
 * **首次打开**要不要用「上次离开时的指纹」做基准？
 *
 * ★ 2026-12-04 实测踩到：一开始「首次一律只记基准、不提示」，结果用户守着
 *   一个已经打开的页面等数据刷新，轮询到了新指纹 —— 但如果他刚打开又赶上发布，
 *   或者中途切过一次标签（sessionStorage 还没写过），这一版就**静默吞掉**了，
 *   用户永远看不到"本页数据已更新"。
 *
 * 现在改成：只要这份数据**不是这次打开页面时就已经在用的那一版**，就提示。
 * 判断靠 sessionStorage 里上次记录的指纹（同一标签页内有效）：
 *   · 有记录且与当前不同 → 说明页面在跑旧数据 → **提示**
 *   · 没有记录 → 真·第一次访问，页面加载的就是最新数据 → 只记基准，不提示
 */
const storageKey = (p: string) => `data_ver:${p}`;

/**
 * 数据版本检查：**只在本页用到的数据真变了**的时候才提示刷新。
 *
 * 用法：在 App.vue 里 `useDataVersionCheck()` 一次即可 —— 内部 watch 当前路由，
 * 换页面自动切到新页面的数据清单，不用每个页面各自调用。
 *
 * @param interval 轮询间隔（毫秒），默认 2 分钟
 */
export function useDataVersionCheck(interval = 2 * 60_000) {
  const route = useRoute();
  const hasNewData = ref(false);
  // 已经提示过的那一版指纹：同一版本不重复弹
  let notifiedSig = "";
  // ★ 2026-12-17：**同一时间只允许存在一条提醒**（用户截图里叠了两条）。
  //   原因：check() 由 ①定时器 ②visibilitychange ③watch(route.path) 三路并发调用，
  //   且 await fetchMeta() 之后没有"是否已在弹"的检查 ⇒ 两路同时拿到新指纹就各弹一次。
  //   这里做两件事：
  //     ① 只要还有一条没关，就**不再弹第二条**（哪怕数据又变了一版，等用户关掉再说）；
  //     ② 记录当前那条的句柄，新的要弹之前先把旧的关掉，保证视觉上永远只有一条。
  let activeNotice: { close: () => void } | null = null;
  let checking = false; // 同一时刻只允许一次 check 在飞，避免并发重复弹
  const safeInterval = Math.max(20_000, interval);

  /** 当前页关心的文件（响应式依赖 route.path） */
  const filesOf = () => dataFilesOf(route.path || "");

  const remember = (p: string, sig: string) => {
    seen.set(p, sig);
    try {
      sessionStorage.setItem(storageKey(p), sig);
    } catch {
      /* 忽略 */
    }
  };

  const closeNotice = () => {
    if (activeNotice) {
      try {
        activeNotice.close();
      } catch {
        /* 忽略 */
      }
      activeNotice = null;
    }
    hasNewData.value = false;
  };

  const check = async () => {
    if (checking) return; // 上一轮还没回来（网络慢）就别再发一轮，否则会并发弹两条
    checking = true;
    try {
      const p = route.path || "";
      const files = filesOf();
      if (!files.length) return; // 不依赖静态数据的页面（表单/系统管理等）不检查

      const meta = await fetchMeta();
      const sig = signatureOf(meta, files);
      if (!sig) return; // _meta.json 还没生成（老产物）→ 静默跳过，不误报

      let last = seen.get(p);
      if (last === undefined) {
        // 页面内跳转/软刷新后，从 sessionStorage 找回上次的基准
        try {
          last = sessionStorage.getItem(storageKey(p)) || "";
        } catch {
          last = "";
        }
        if (!last) {
          // 真·第一次打开：页面加载的就是最新那版 → 只记基准，不提示
          remember(p, sig);
          return;
        }
        seen.set(p, last);
      }

      if (sig === last) return;

      remember(p, sig); // 先更新基准，避免每轮都弹
      if (sig === notifiedSig) return;
      notifiedSig = sig;
      if (activeNotice) return; // ★ 已经有一条提醒挂着，就不再叠一条（等用户关掉）
      hasNewData.value = true;
      activeNotice = ElNotification({
        title: "本页数据已更新",
        message: `「${document.title || "当前页面"}」的数据刚刷新过，点我重新加载`,
        duration: 0, // 不自动关闭，等用户处理
        position: "bottom-right",
        onClick: () => {
          closeNotice();
          window.location.reload();
        },
        onClose: () => {
          activeNotice = null;
          hasNewData.value = false;
        },
        customClass: "data-update-notice",
      });
    } finally {
      checking = false;
    }
  };

  let timer: ReturnType<typeof setInterval> | undefined;
  // 切回标签页立即检查，不用等下一个轮询周期
  const onVisible = () => {
    if (!document.hidden) check();
  };

  // 换页面：作废上一页的提示状态，并按新页面立刻比对一次
  watch(
    () => route.path,
    () => {
      closeNotice(); // 换页时把上一页那条提醒收掉，别带到新页面
      notifiedSig = "";
      check();
    }
  );

  onMounted(() => {
    check();
    timer = setInterval(check, safeInterval);
    document.addEventListener("visibilitychange", onVisible);
  });

  onUnmounted(() => {
    if (timer) clearInterval(timer);
    document.removeEventListener("visibilitychange", onVisible);
    closeNotice();
  });

  return { hasNewData };
}
