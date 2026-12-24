<!--
  领星库存（恒信 LM739，全量、可查询）+ 帕沃尔两个仓并排看

  2026-11-02 用户要求：把两个店铺的总库存放到库存跟踪页下（现 /product/stock-track；
  当天稍后又把「库存跟踪 / 头程跟踪」整组搬到与 TEMU 运营同级的「产品-库存」），
  加查询功能，并细分「产品 - 尺码 - 哪个账号」的库存。

  ⚠ 2026-11-02 晚用户通知：**领星 14450（帕沃尔）账号已停用**，以后只去 LM739 校验；
  加州3 的库存**改从帕沃尔库存链接更新**。所以本视图的数据源变成两份：
    ① public/data/linxing-stock.json  —— 领星 LM739（恒信）
    ② public/data/pw-stock.json       —— 帕沃尔库存页 加州3仓 + kansas仓
  两个帕沃尔仓各占一列，**不相加**进领星那列；「总库存」列才是三者相加：
  恒信可用 + 加州3 + Kansas（2026-11-06 用户确认，不再用领星 totalAmount）。

  三种看法（切换）：
    ① 按产品：同一个 SKU 的多仓行合并成一行，右侧拆「领星账号 / 帕沃尔两仓」几列 ——
       这就是用户要的「细分到产品-尺码-哪个账号」。
    ② 按仓库：每仓一行，看货具体压在哪个仓。
    ③ 原始明细：接口返回什么就显示什么，便于对账。

  ⚠ 基准/限额/销量这几张卡与表格仍是领星口径（totalAmount / availableAmount），
  只有「总库存」列是三项相加 —— 两者别混。
-->
<template>
  <div class="lx-panel">
    <!-- 汇总 -->
    <el-row :gutter="12" class="lx-stats">
      <el-col v-for="s in stats" :key="s.label" :xs="12" :sm="8" :md="6" :lg="3">
        <el-card shadow="never" :body-style="{ padding: '10px 14px' }">
          <div class="lx-stat__label">{{ s.label }}</div>
          <div class="lx-stat__value" :style="{ color: s.color }">{{ s.value }}</div>
          <div class="lx-stat__hint">{{ s.hint }}</div>
        </el-card>
      </el-col>
    </el-row>

    <!-- 查询条 -->
    <div class="lx-bar">
      <el-radio-group v-model="view" size="default">
        <el-radio-button value="product">按产品</el-radio-button>
        <el-radio-button value="warehouse">按仓库</el-radio-button>
        <el-radio-button value="raw">原始明细</el-radio-button>
      </el-radio-group>

      <el-input
        v-model="kwInput"
        size="default"
        clearable
        placeholder="搜 产品名 / 款号 / 尺码 / SKU，如 204203 或 -XL"
        style="width: 320px"
      >
        <template #prefix><el-icon><Search /></el-icon></template>
      </el-input>

      <el-select v-model="acctPick" size="default" style="width: 150px">
        <el-option label="全部账号" value="" />
        <el-option
v-for="a in data.accounts" :key="a.tag"
                   :label="`${a.label}（${a.tag}）`" :value="a.tag" />
      </el-select>

      <el-select
v-model="whPick" size="default" clearable style="width: 190px"
                 placeholder="全部仓库">
        <el-option v-for="w in data.warehouses" :key="w" :label="w" :value="w" />
      </el-select>

      <el-input-number
v-model="minQty" :min="0" :step="10" size="default"
                       style="width: 130px" controls-position="right" />

      <span class="lx-bar__hint">领星总库存 ≥ {{ minQty }}</span>
      <!--
        可售天数筛选（2026-11-09 用户先要「≤7 天」，随后追加「≤3 天」）。
        口径与飞书预警群完全一致：总库存（= 恒信可用 + 帕沃尔加州3 + Kansas，即「总库存」列）
        ÷ 7天日均，且 7天日均 > 0。按钮上带实时计数，再点一次取消。
      -->
      <el-tooltip placement="top" :content="lowDaysTip">
        <el-button-group class="lx-lows-group">
          <el-button
v-for="d in LOW_DAYS_OPTIONS" :key="d" size="default" plain
                     :type="onlyLowDays === d ? 'danger' : ''"
                     :class="{ 'lx-lows': onlyLowDays === d }"
                     @click="onlyLowDays = onlyLowDays === d ? 0 : d">
            可售 ≤ {{ d }} 天
            <span class="lx-lows__n">{{ lowCounts[d] ?? 0 }}</span>
          </el-button>
        </el-button-group>
      </el-tooltip>
      <el-button size="default" plain @click="reset">重置</el-button>
      <!--
        3天/14天日均默认隐藏（用户 2026-11-11：正常情况下不显示，需要时自己展开）。
        放在筛选条最右，点一下两列一起进出，比 el-table 自带的列设置好找。
      -->
      <el-button size="default" plain :type="dailyExtra ? 'primary' : ''"
                 class="lx-bar__extra"
                 :title="dailyExtra ? '收起 3天/14天日均' : '展开 3天/14天日均'"
                 @click="dailyExtra = !dailyExtra">
        {{ dailyExtra ? "收起 3/14天日均" : "展开 3/14天日均" }}
      </el-button>
    </div>

    <div class="lx-count">
      命中 <b>{{ shown.length }}</b> 行 ｜ 领星总库存合计 <b>{{ numSum(shown, "total") }}</b> ｜
      可用合计 <b>{{ numSum(shown, "avail") }}</b>
      <span class="lx-tip">
        这里的「总库存」是领星 totalAmount（可用 + 锁定 + 在途 + 箱 + FBA 退货），仅用于筛选；
        表内「总库存」列 = 恒信可用 + 帕沃尔 加州3 + Kansas
      </span>
    </div>

    <!--
      ① 按产品：一个 SKU 一行，账号分开列。
      排序固定为「产品（款号+套系）→ 尺码 XS→XXL」：默认按 _product 排，
      点任何表头也只是在产品分组内重排，不会把同一产品的尺码拆散。
      ⚠ 2026-11-04 用户决定：这一视图改**分页**（每页 100 行），不用虚拟滚动 ——
      虚拟滚动下 tooltip 要等滚停才响应，体感迟滞；分页固定渲染 100 行，
      首屏快、悬停即出、每页数据也是完整的分组（产品不会被切在两页里）。
    -->
    <el-table
v-if="view === 'product'" ref="tableRef" :data="tableData" size="small" stripe border
              height="560" class="lx-table"
              :show-summary="!inlineSummary" :summary-method="summaryRow"
              :row-class-name="rowClassName"
              :default-sort="{ prop: '_product', order: 'ascending' }">
      <!--
        产品名：★ 2026-11-18 用户要求「单击产品名即可复制」——
        点一下把这一格的产品名（如 `2032-4SetB-XL`）写进剪贴板，方便直接粘去领星/帕沃尔搜。
        合计行不是真实产品，不给复制。
      -->
      <el-table-column prop="productName" label="产品名（领星）" min-width="210" show-overflow-tooltip>
        <template #default="{ row }">
          <span v-if="asRow(row)._isSummary" class="lx-dim">{{ asRow(row)._pname }}</span>
          <span v-else class="lx-copy" title="点击复制产品名" @click="copyText(asRow(row)._pname || '')">
            {{ asRow(row)._pname }}
          </span>
        </template>
      </el-table-column>
      <el-table-column prop="code" label="款号" width="92" sortable>
        <template #default="{ row }">{{ codeShow(row.code) }}</template>
      </el-table-column>
      <el-table-column prop="variant" label="套系" width="100" />
      <!--
        尺码：显示用 size，排序用隐藏的 _sizeKey（XS→S→M→L→XL→XXL→3XL…）。
        和 _product 一起构成固定排序，所以每个产品都是从小码排到大码。
      -->
      <el-table-column prop="_sizeKey" label="尺码" width="80" align="center" sortable>
        <template #default="{ row }">{{ row.size || "—" }}</template>
      </el-table-column>
      <!--
        ⚠ 2026-11-04 用户要求「留着红框的列」：总库存 / 可用 / 帕沃尔 加州3 / 帕沃尔 Kansas / 核对。
        锁定、在途、恒信、仓库分布几列都去掉了。
        「可用」改成 **恒信可用**（领星 LM739 的 availableAmount）—— 帕沃尔的现货看右面两列，
        不再混进这个数里。
        ⚠ 2026-11-05 用户要求：「总库存」= 恒信可用 + 帕沃尔两仓代发库存。
        2026-11-06 再次确认：**不是领星导出的那个总库存（totalAmount）**，
        任何时候都按三项相加算，数据侧（stock-track.json 的 lxTotal）也是这么出的。
      -->
      <el-table-column
prop="_gt" label="总库存" width="120" align="right" sortable
                       :sort-by="(row: never) => grandTotalKey(row)">
        <template #default="{ row }">
          <el-tooltip v-if="!asRow(row)._isSummary" placement="top" :content="asRow(row)._gtTip">
            <!-- 用户 2026-11-16：总库存要做成整张表第一眼看到的数字 ⇒ 琥珀色胶囊 + 800 字重 -->
            <span class="lx-gt">{{ asRow(row)._gt }}</span>
          </el-tooltip>
          <b v-else class="lx-sum-cell">{{ asRow(row)._gt }}</b>
        </template>
      </el-table-column>
      <el-table-column prop="avail" label="恒信可用" width="110" align="right" sortable :sort-by="'avail'">
        <template #default="{ row }">
          <el-tooltip v-if="!asRow(row)._isSummary" placement="top" content="领星 LM739（恒信）的可用库存，可立即发">
            <!-- 用户 2026-11-11：数字改成「查产品 / 查库存」那种蓝色，一眼能扫 -->
            <span class="lx-num">{{ num(row.avail) }}</span>
          </el-tooltip>
          <span v-else class="lx-sum-cell">{{ num(asRow(row).avail) }}</span>
        </template>
      </el-table-column>
      <!--
        在途（总在途）：★ 2026-11-11 用户要求把「帕沃尔在途」并进来 =
            领星 transportAmount（恒信在途） + 帕沃尔两仓「代发途中」
        悬浮显示**帕沃尔那两个仓的参考单号明细**（用户给的样例就是这张表：
        在途合计 N 件（X 个单号）/ 参考单号 / 渠道 / 日期 / 件数 / 仓）。
        点击数字仍然跳到头程跟踪（沿用 2026-11-04 的约定）。
      -->
      <el-table-column prop="_transit" label="在途" width="110" align="right" sortable
                       :sort-by="(row: never) => transitSortKey(row)">
        <template #default="{ row }">
          <el-tooltip
v-if="!asRow(row)._isSummary" placement="top"
                      :content="asRow(row)._transitTip" raw-content>
            <el-link
v-if="asRow(row)._shipHref" type="info" :underline="false"
                     target="_blank" rel="noopener" :href="asRow(row)._shipHref">
              {{ asRow(row)._transitS }}
            </el-link>
            <span v-else :class="{ 'lx-dim': !asRow(row)._transit }">
              {{ asRow(row)._transitS }}
            </span>
          </el-tooltip>
          <!-- 合计行：不显示悬浮/链接，只给数 -->
          <span v-else class="lx-sum-cell">{{ asRow(row)._transitS }}</span>
        </template>
      </el-table-column>
      <!--
        3天日均（2026-11-11 用户要求：放在「7天日均」左边，**默认隐藏**，
        点筛选条右边「展开 3/14天日均」自己打开）。口径与 7天日均同源：
        十部库存表「总销售表 → 最近3天日均」，按款-套系-尺码各店铺相加。

        ⚠ 2026-11-11 踩坑：el-table 的列是有状态的，`v-if` 切换列会导致后面
        已排好的列宽/顺序错位（用户报「点不开、看不到」）。所以两列**一直存在**，
        用 `v-show` 切显隐 —— 列结构不变，只是宽度塌陷。见 .lx-col-hidden 样式。
      -->
      <el-table-column
v-show="dailyExtra" prop="daily3" label="3天日均" width="100"
                       align="right" sortable :sort-by="'daily3'"
                       :class-name="dailyExtra ? '' : 'lx-col-hidden'">
        <template #header>
          <div class="lx-daily-head">
            <span class="lx-daily-head__name">3天日均</span>
            <span class="lx-daily-head__date">{{ dailyDate }}</span>
          </div>
        </template>
        <template #default="{ row }">
          <b v-if="asRow(row)._isSummary" class="lx-sum-cell">{{ dailySumS(row, "daily3") }}</b>
          <span v-else :class="{ 'lx-dim': row.daily3 == null }">
            {{ row.daily3 == null ? "—" : row.daily3.toFixed(1) }}
          </span>
        </template>
      </el-table-column>
      <!--
        7天日均：★ 2026-11-11 用户定案换成**十部半托管库存管理表**的「总销售表 → 最近7天日均」
        （不再从 warehouse-probe 看板抓）。按「款号-套系-尺码」把各店铺（TM-BH / TM-BEL /
        SHEIN-BS / TK-TSA …）相加，文件取自 D:\together\Inventory table 里最新那份。

        日均日期：★ 2026-11-11 用户要求挪到**这个表头下面**（原来是独立一列），
        作为表头的第二行小字，标明这列数截止到哪天 ——
        这样不占列宽，也不会在数据行里重复 5 次同一个日期。
      -->
      <!-- 列宽放宽到 132：两行表头（7天日均 / 日期）各占一行，不用挤成一小坨 -->
      <el-table-column prop="daily" label="7天日均" width="132" align="right" sortable :sort-by="'daily'">
        <template #header>
          <div class="lx-daily-head">
            <span class="lx-daily-head__name">7天日均</span>
            <span class="lx-daily-head__date">{{ dailyDate }}</span>
          </div>
        </template>
        <template #default="{ row }">
          <!-- 合计行：直接把各行日均相加（2026-11-16 用户要求补汇总） -->
          <b v-if="asRow(row)._isSummary" class="lx-sum-cell">{{ dailySumS(row) }}</b>
          <el-tooltip v-else placement="top" :content="dailyTip(row)">
            <span :class="{ 'lx-dim': !row.daily }">
              {{ row.daily ? row.daily.toFixed(1) : "—" }}
            </span>
          </el-tooltip>
        </template>
      </el-table-column>
      <!--
        14天日均（2026-11-11 用户要求：放在「7天日均」右边，**默认隐藏**，
        和 3天日均 同一个开关）。口径同源：台账「最近14天日均」。
      -->
      <el-table-column
v-show="dailyExtra" prop="daily14" label="14天日均" width="100"
                       align="right" sortable :sort-by="'daily14'"
                       :class-name="dailyExtra ? '' : 'lx-col-hidden'">
        <template #header>
          <div class="lx-daily-head">
            <span class="lx-daily-head__name">14天日均</span>
            <span class="lx-daily-head__date">{{ dailyDate }}</span>
          </div>
        </template>
        <template #default="{ row }">
          <b v-if="asRow(row)._isSummary" class="lx-sum-cell">{{ dailySumS(row, "daily14") }}</b>
          <span v-else :class="{ 'lx-dim': row.daily14 == null }">
            {{ row.daily14 == null ? "—" : row.daily14.toFixed(1) }}
          </span>
        </template>
      </el-table-column>
      <!--
        可售天数（2026-11-09 加）：总库存 ÷ 7天日均，和「库存不足 7 天」筛选、飞书预警同一口径。
        ≤7 天标红，方便和筛选按钮对照着看。
      -->
      <el-table-column prop="_days" label="可售天数" width="100" align="right" sortable
                       :sort-by="(row: never) => daysSortKey(row)">
        <template #default="{ row }">
          <!--
            合计行的可售天数：**总库存合计 ÷ 7天日均合计**（加权），
            不是「各行的天数相加」—— 那样没有意义（2026-11-16 用户要求补汇总）。
          -->
          <b v-if="asRow(row)._isSummary" class="lx-sum-cell">{{ daysShow(asRow(row)._days) }}</b>
          <el-tooltip v-else placement="top" :content="daysTip">
            <span :class="asRow(row)._days != null && asRow(row)._days! <= redDays ? 'lx-low' : 'lx-dim'">
              {{ daysShow(asRow(row)._days) }}
            </span>
          </el-tooltip>
        </template>
      </el-table-column>
      <!--
        帕沃尔两个仓各一列，代发库存（现货，可发），取自
        https://www.powerwarehouse.net/stock.php?act=list。
        领星 14450（帕沃尔）2026-11-02 停用后，加州3 只能从这里看到；两个仓不相加。
        ⚠ 2026-11-11 用户要求：原来的「帕沃尔在途」独立列已并入「在途」（总在途）。
      -->
      <el-table-column
prop="_ca3" label="帕沃尔 加州3" width="112" align="right" sortable
                       :sort-by="(row: never) => pwSortKey('加州3仓', row)">
        <template #default="{ row }">
          <el-tooltip v-if="!asRow(row)._isSummary" placement="top" :content="asRow(row)._ca3Tip" raw-content>
            <span v-if="asRow(row)._ca3 == null" class="lx-dim">—</span>
            <el-link
v-else-if="(asRow(row)._ca3 ?? 0) > 0" type="success"
                     :underline="false" @click="openRefs('加州3仓', row)">
              {{ asRow(row)._ca3S }}
            </el-link>
            <span v-else class="lx-dim">{{ asRow(row)._ca3S }}</span>
          </el-tooltip>
          <b v-else class="lx-sum-cell">{{ asRow(row)._ca3S }}</b>
        </template>
      </el-table-column>
      <el-table-column
prop="_ks" label="帕沃尔 Kansas" width="122" align="right" sortable
                       :sort-by="(row: never) => pwSortKey('kansas仓', row)">
        <template #default="{ row }">
          <el-tooltip v-if="!asRow(row)._isSummary" placement="top" :content="asRow(row)._ksTip" raw-content>
            <span v-if="asRow(row)._ks == null" class="lx-dim">—</span>
            <el-link
v-else-if="(asRow(row)._ks ?? 0) > 0" type="success"
                     :underline="false" @click="openRefs('kansas仓', row)">
              {{ asRow(row)._ksS }}
            </el-link>
            <span v-else class="lx-dim">{{ asRow(row)._ksS }}</span>
          </el-tooltip>
          <b v-else class="lx-sum-cell">{{ asRow(row)._ksS }}</b>
        </template>
      </el-table-column>
      <!--
        核对 = 恒信在领星的「产品库存」报表页（https://oms.xlwms.com/report/stock）。

        ⚠ 2026-11-04 用户实测定案：那页是 SPA，URL 参数**完全不起作用**
          （searchKey / keyword / productName 都试过，服务端返回同一个壳，
           前端也没有读 query 的逻辑），所以这里就做一个**纯跳转**，
          不要再塞假参数、也不弹"已复制"的提示 —— 用户体验就是"点了打开页面"。
          进页面后把搜索下拉切成「产品名称」再输入即可。
      -->
      <el-table-column label="核对" width="76" align="center">
        <template #default="{ row }">
          <el-link
v-if="row.code && !asRow(row)._isSummary" type="primary" :underline="false" target="_blank" rel="noopener"
                   :href="productUrl(asRow(row)._lxSku || rowKeyword(row))" @click="copyKeyword(row)">
            查产品
          </el-link>
          <span v-else class="lx-dim">—</span>
        </template>
      </el-table-column>
      <!--
        帕沃尔库存页核对：带「款号-套系-尺码」作为关键词过去搜
        （2026-11-04 用户要求：这一列也要携带关键词，而不是只打开库存首页）。
        帕沃尔页面的搜索参数实测是 `keywords`（stock.php 表单里的 name）。
      -->
      <el-table-column label="帕沃尔核对" width="104" align="center">
        <template #default="{ row }">
          <el-link
v-if="row.code && !asRow(row)._isSummary" type="success" :underline="false" target="_blank"
                   :href="asRow(row)._pwHref">
            查库存
          </el-link>
          <span v-else class="lx-dim">—</span>
        </template>
      </el-table-column>
    </el-table>

    <el-table
v-else-if="view === 'warehouse'" :data="shown" size="small" stripe border
              height="560" virtual class="lx-table">
      <el-table-column prop="wh" label="仓库" width="190" />
      <el-table-column prop="acctLabel" label="账号" width="94" />
      <el-table-column prop="productName" label="产品名" min-width="210" show-overflow-tooltip />
      <el-table-column prop="code" label="款号" width="92" />
      <el-table-column prop="size" label="尺码" width="72" align="center" />
      <el-table-column label="总库存" width="110" align="right" sortable :sort-by="'total'">
        <template #default="{ row }"><b>{{ num(row.total) }}</b></template>
      </el-table-column>
      <el-table-column label="可用" width="94" align="right">
        <template #default="{ row }">{{ num(row.avail) }}</template>
      </el-table-column>
      <el-table-column label="锁定" width="90" align="right">
        <template #default="{ row }">{{ num(row.lock) }}</template>
      </el-table-column>
      <el-table-column label="在途" width="90" align="right">
        <template #default="{ row }">{{ num(row.transit) }}</template>
      </el-table-column>
      <!--
        领星缺尺码 ≠ 没这个 SKU：integratedInventory 只返回「有库存记录」的行，
        某个尺码全仓为 0 时整行不出现（用户 2026-11-04 说明）。
        这里跳恒信产品库存页 report/stock 核对。
      -->
      <el-table-column label="核对" width="76" align="center">
        <template #default="{ row }">
          <el-link
v-if="row.code && !asRow(row)._isSummary" type="primary" :underline="false" target="_blank" rel="noopener"
                   :href="productUrl(asRow(row)._lxSku || rowKeyword(row))" @click="copyKeyword(row)">
            查产品
          </el-link>
          <span v-else class="lx-dim">—</span>
        </template>
      </el-table-column>
      <el-table-column prop="sku" label="SKU" width="140" show-overflow-tooltip />
      <el-table-column prop="operateTime" label="最后变动" width="150" />
    </el-table>


    <!-- ③ 原始明细（同样虚拟滚动） -->
    <!--
      注意：这里不能先写一段 HTML 注释再写 v-else —— Vue 编译器要求 v-if / v-else
      紧邻，中间夹注释会报 parsing error，所以注释统一写在 v-else 那一行的上面。
    -->
    <el-table v-else :data="shown" size="small" stripe border height="560" virtual class="lx-table">
      <el-table-column prop="acctLabel" label="账号" width="90" />
      <el-table-column prop="wh" label="仓库" width="180" />
      <el-table-column prop="productName" label="产品名" min-width="220" show-overflow-tooltip />
      <el-table-column prop="sku" label="SKU" width="140" show-overflow-tooltip />
      <el-table-column label="总库存" width="104" align="right" sortable :sort-by="'total'">
        <template #default="{ row }"><b>{{ num(row.total) }}</b></template>
      </el-table-column>
      <el-table-column label="可用" width="88" align="right">
        <template #default="{ row }">{{ num(row.avail) }}</template>
      </el-table-column>
      <el-table-column label="锁定" width="88" align="right">
        <template #default="{ row }">{{ num(row.lock) }}</template>
      </el-table-column>
      <el-table-column label="在途" width="88" align="right">
        <template #default="{ row }">{{ num(row.transit) }}</template>
      </el-table-column>
      <el-table-column label="箱库存" width="88" align="right">
        <template #default="{ row }">{{ num(row.box) }}</template>
      </el-table-column>
      <el-table-column label="FBA退货" width="94" align="right">
        <template #default="{ row }">{{ num(row.fbaReturn) }}</template>
      </el-table-column>
      <el-table-column prop="operateTime" label="最后变动" width="150" />
    </el-table>

    -->
    <!-- 分页条（只给「按产品」用；总数在筛选结果上算，搜索后自动回到第 1 页） -->
    <el-pagination
      v-if="view === 'product'"
      v-model:current-page="page"
      v-model:page-size="pageSize"
      class="lx-pager"
      size="small"
      background
      layout="total, sizes, prev, pager, next, jumper"
      :total="totalRows"
      :page-sizes="[50, 100, 200, 500]"
    />

    <!--
      帕沃尔代发库存明细弹窗：点「帕沃尔 加州3 / Kansas」里大于 0 的数字打开。
      内容 = 帕沃尔后台点同一个数字看到的那张表，这里只留用户要的「参考单号」。
    -->
    <el-dialog v-model="refsOpen" width="720px" :title="refsTitle" append-to-body>
      <div class="lx-refs__meta">
        {{ refsWh }} · 代发库存 <b>{{ refsStock }}</b> 件 ·
        参考单号 <b>{{ refsList.length }}</b> 个 ·
        <span class="lx-dim">抓取 {{ refs.generatedAt || "—" }}</span>
      </div>
      <el-table :data="refsList" size="small" stripe border max-height="420">
        <el-table-column prop="ref" label="参考单号" width="130">
          <template #default="{ row }">
            <el-link type="primary" :underline="false" @click="copyText(row.ref)">
              {{ row.ref }}
            </el-link>
          </template>
        </el-table-column>
        <el-table-column prop="qty" label="件数" width="80" align="right" />
        <el-table-column prop="left" label="剩余" width="80" align="right" />
        <el-table-column prop="in" label="入库时间" width="160" />
        <el-table-column label="箱号" min-width="240">
          <template #default="{ row }">
            <span class="lx-refs__box">{{ (row.boxes || []).join(" / ") || "—" }}</span>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!refsList.length" class="lx-refs__empty">
        {{ refs.generatedAt
          ? "还没抓到这个 SKU 的参考单号（pw-refs.json 里没有它，可能这版还没跑到）"
          : "参考单号还没生成（每天 17:30 随库存任务一起抓）" }}
      </div>
      <div class="lx-refs__tip">
        参考单号就是帕沃尔后台点「代发库存」数字弹出来的那张表里的「参考单号」，可直接复制去查。
        <el-link type="success" :underline="false" :href="PW_LIST_URL" target="_blank">
          去帕沃尔库存页 →
        </el-link>
      </div>
      <template #footer>
        <el-button @click="refsOpen = false">关闭</el-button>
      </template>
    </el-dialog>

    <!-- 口径 -->
    <div class="lx-rule">
      <p><b>领星账号</b>：<span v-for="a in data.accounts" :key="a.tag" class="lx-acct-tag">
        {{ a.label }}（{{ a.tag }}）{{ a.ok ? `${a.rows} 行` : "拉取失败" }}
      </span><span class="lx-dim">14450（帕沃尔）2026-11-02 起已停用，不再拉取</span></p>
      <p><b>帕沃尔</b>：<span v-for="w in pw.whs || []" :key="w.wh" class="lx-acct-tag">
        {{ w.wh }} {{ w.rows }} 行 / 代发库存 {{ num(w.stock) }}
      </span><span class="lx-dim">抓取时间 {{ pw.generatedAt || "—" }}；加州3 由帕沃尔库存页提供</span></p>
      <p><b>口径</b>：{{ data.rule.note }}</p>
      <p><b>数据源</b>：{{ data.rule.source }}；{{ pw.rule.source }}</p>
      <p><b>刷新</b>：随库存跟踪定时任务一起跑（每天 17:30），抓取时间 {{ data.generatedAt || "—" }}</p>
    </div>
  </div>
</template>

<script setup lang="ts">
  import StockTrackAPI from "@/api/temu/stock-track";
  import type {
    LinxingInboundData,
    LinxingItem,
    LinxingStockData,
    PwRefItem,
    PwRefsData,
    RefChannelData,
    PwStockData,
  } from "@/api/temu/stock-track";

  defineOptions({ name: "LinxingStockPanel" });

  /**
   * 父页面通过 ?kw= 传进来的关键词（库存跟踪页「查产品」跳过来时用）。
   * 数据本来就是我们自己拉的 306 行，不必跳去恒信网页版。
   */
  const props = defineProps<{ kw?: string }>();

  const loading = ref(false);
  const view = ref<"product" | "warehouse" | "raw">("product");
  /**
   * ⚠ 2026-11-07 用户反馈「搜索框输入款号会卡顿」：输入框绑的是**即时值**，
   * 真正的筛选关键词 `keyword` 延迟 200ms 才跟上（防抖）。
   * 否则每敲一个字都会重算 filtered + shown（合并、排序 700+ 行、改 8 个格子），
   * 连续打字时主线程一直被占着，表现为"一句话打不完"。
   */
  const kwInput = ref(props.kw || "");
  const keyword = ref(kwInput.value);
  let kwTimer: ReturnType<typeof setTimeout> | null = null;
  watch(kwInput, (v) => {
    if (kwTimer) clearTimeout(kwTimer);
    kwTimer = setTimeout(() => {
      keyword.value = String(v || "");
      kwTimer = null;
    }, 200);
  });
  onBeforeUnmount(() => {
    if (kwTimer) clearTimeout(kwTimer);
  });
  watch(
    () => props.kw,
    (v) => {
      const s = String(v || "");
      kwInput.value = s;
      keyword.value = s;
      page.value = 1;
    }
  );
  const acctPick = ref("");
  const whPick = ref("");
  const minQty = ref(0);
  /** 「只显示可售 ≤N 天」（筛选条右侧的按钮组，0 = 不筛） */
  const LOW_DAYS_OPTIONS = [3, 7] as const;
  const onlyLowDays = ref(0);
  /** 3天/14天日均两列（用户 2026-11-11：默认隐藏，点按钮展开） */
  const dailyExtra = ref(false);

  /**
   * 7天日均的**数据日期**（用户 2026-11-11：加在「7天日均」下面，表示这列是哪天的数）。
   * 来源是十部库存表 `十部半托管-库存管理表2026.11.10.xlsx` —— 文件名里就是数据日期，
   * 抠不出来就退回该文件的修改日期（页面自己没法读 xlsx，只能看 dailyFile 名）。
   */
  const dailyDate = computed(() => {
    const f = String(data.value.dailyFile || "");
    const m = f.match(/(\d{4})\.(\d{1,2})\.(\d{1,2})/);
    if (m) return `${m[1]}-${m[2].padStart(2, "0")}-${m[3].padStart(2, "0")}`;
    return "—";
  });

  const data = ref<LinxingStockData>({
    generatedAt: "",
    accounts: [],
    warehouses: [],
    total: 0,
    totalQty: 0,
    availQty: 0,
    items: [],
    dailyHit: 0,
    dailySource: "",
    dailyFile: "",
    rule: { note: "", source: "" },
  });

  /** 帕沃尔库存（加州3仓 + kansas仓，独立数据源，用于并排那两列） */
  /** 头程跟踪（提供入库单的「预计到架日」）；读不到就空表，预售判定退回领星 expected */
  const shipment = ref<{ rows: { inboundNo?: string; predictedShelf?: string; arriveDate?: string; expectedDate?: string }[] }>({ rows: [] });

  const pw = ref<PwStockData>({
    generatedAt: "",
    warehouse: "",
    total: 0,
    scanned: 0,
    pages: 0,
    items: [],
    rule: { note: "", source: "" },
  });

  async function load() {
    loading.value = true;
    // ⚠ 2026-11-04 性能：四份 JSON 原来是**串行** await（99+205+249+84 KB，
    //   首屏实测 8.4 秒）。改成并发拉，只用「领星那份」决定首屏能不能出表，
    //   其余三份到了再补（都不阻塞）。帕沃尔索引在它自己的 promise 里建。
    const pLx = StockTrackAPI.getLinxingStock();
    const pPw = StockTrackAPI.getPwStock().then((d) => {
      pw.value = d;
      buildPwIndex(d.items);
      return d;
    });
    const pIn = StockTrackAPI.getLinxingInbound().then((d) => (inbound.value = d));
    const pShip = fetch(`${import.meta.env.BASE_URL}data/shipment-track.json`, { cache: "no-cache" })
      .then((r) => (r.ok ? r.json() : { rows: [] }))
      .then((d) => (shipment.value = d))
      .catch(() => undefined);
    const pRef = StockTrackAPI.getPwRefs().then((d) => (refs.value = d));
    const pCh = StockTrackAPI.getRefChannel().then((d) => (channel.value = d));

    try {
      data.value = await pLx;
    } catch (e) {
      ElMessage.error(e instanceof Error ? e.message : "加载领星库存失败");
    } finally {
      loading.value = false;
    }
    // 其余三份失败都不打断视图（对应列显示 —，悬浮提示"还没生成"）
    await Promise.allSettled([pPw, pIn, pRef, pCh, pShip]);
  }
  onMounted(load);

  /**
   * 帕沃尔索引：先按仓分，再按「款号|变体|尺码」归一化后聚合。
   *
   * 两边的 SKU 写法不同（领星 `BS2-204203-4SetA-M`、帕沃尔 `BS-207220-4SetA-XXL`），
   * 不能直接拿 productName 对，所以按三元组对齐。
   * ⚠ 2026-11-04 性能：原来用 computed，进页面时第一次渲染要同步建两遍索引
   * （pwIndex + pwRowIndex，各 ~1300 行），再叠加 900+ 个产品分组的排序，
   * 主线程会卡住 1 秒以上 —— 这就是「一进页面就卡」的主因。
   * 现在改成加载完只建一次（立即执行，不进 computed），渲染时纯查表。
   */
  const pwIndex = shallowRef(new Map<string, Map<string, number>>());
  /** 帕沃尔「款|变体|尺码」→ { 仓: 代发库存 }（合成一行时用，与 pwIndex 同源） */
  const pwRowIndex = shallowRef(new Map<string, Record<string, number>>());
  /** 帕沃尔在途：仓 → 「款|变体|尺码」→ 代发途中件数（页面「帕沃尔在途」列） */
  const pwTransitIndex = shallowRef(new Map<string, Map<string, number>>());
  /**
   * 「仓|款|变体|尺码」→ Fnsku 数组。
   *
   * ⚠ 2026-11-04 性能：原来 pwFnskuAll() **每次都遍历 1,295 行** pw.items 找 Fnsku，
   *   而它被悬浮提示、弹窗、搜索过滤反复调用 —— 实测输入一个字符要 243~1400ms，
   *   首屏还有个 861ms 长任务。改成加载时一次建档，运行时 O(1) 查表。
   */
  const pwFnskuIndex = shallowRef(new Map<string, string[]>());

  function buildPwIndex(list: PwStockData["items"]) {
    const m = new Map<string, Map<string, number>>();
    const m2 = new Map<string, Record<string, number>>();
    const mt = new Map<string, Map<string, number>>();
    for (const i of list || []) {
      const wh = String(i.wh || "").trim();
      const key =
        i.code && i.variant && i.size
          ? `${i.code}|${i.variant}|${i.size}`
          : `name|${String(i.sku || "").trim()}`;
      let byWh = m.get(wh);
      if (!byWh) {
        byWh = new Map<string, number>();
        m.set(wh, byWh);
      }
      byWh.set(key, (byWh.get(key) || 0) + (Number(i.stock) || 0));

      // 代发途中（在途）单独一张表 —— 与代发库存是两回事，不能混
      const tr = Number(i.transit) || 0;
      if (tr) {
        let tByWh = mt.get(wh);
        if (!tByWh) {
          tByWh = new Map<string, number>();
          mt.set(wh, tByWh);
        }
        tByWh.set(key, (tByWh.get(key) || 0) + tr);
      }

      if (!key.startsWith("name|")) {
        const d = m2.get(key) || {};
        d[wh] = (d[wh] || 0) + (Number(i.stock) || 0);
        m2.set(key, d);
      }
    }
    const fi = new Map<string, string[]>();
    for (const i of list || []) {
      const fn = String((i as { fnsku?: string }).fnsku || "");
      if (!fn || !i.code || !i.variant || !i.size) continue;
      const k = String(i.wh || "").trim() + "|" + i.code + "|" + i.variant + "|" + i.size;
      const arr = fi.get(k);
      if (!arr) fi.set(k, [fn]);
      else if (!arr.includes(fn)) arr.push(fn);
    }
    pwFnskuIndex.value = fi;
    pwIndex.value = m;
    pwRowIndex.value = m2;
    pwTransitIndex.value = mt;
  }

  /** 某行在指定帕沃尔仓的代发库存；匹配不到返回 null（显示 —） */
  const pwAt = (wh: string, row: unknown) => {
    const r = row as { code?: string; variant?: string; size?: string; productName?: string };
    const byWh = pwIndex.value.get(wh);
    if (!byWh) return null;
    if (r.code && r.variant && r.size) {
      const v = byWh.get(`${r.code}|${r.variant}|${r.size}`);
      if (v !== undefined) return v;
    }
    const v2 = byWh.get(`name|${String(r.productName || "").trim()}`);
    return v2 === undefined ? null : v2;
  };

  /** 某行在指定帕沃尔仓的**在途**（代发途中）；没有返回 0 */
  const pwTransitAt = (wh: string, row: unknown) => {
    const r = row as { code?: string; variant?: string; size?: string; productName?: string };
    const byWh = pwTransitIndex.value.get(wh);
    if (!byWh) return 0;
    if (r.code && r.variant && r.size) {
      const v = byWh.get(`${r.code}|${r.variant}|${r.size}`);
      if (v !== undefined) return v;
    }
    const v2 = byWh.get(`name|${String(r.productName || "").trim()}`);
    return v2 === undefined ? 0 : v2;
  };

  /**
   * 某行在某个帕沃尔仓的**逐 Fnsku 明细**（悬浮提示用）。
   * 数据就是 pw-stock.json 的原始 items —— 该仓该「款|变体|尺码」下所有行，
   * 按代发库存倒序，零库存的行也保留（在途可能挂在零库存的 Fnsku 上）。
   */
  const pwDetail = (wh: string, row: unknown): PwStockData["items"] => {
    const r = row as { code?: string; variant?: string; size?: string };
    if (!r.code || !r.variant || !r.size) return [];
    return (pw.value.items || [])
      .filter(
        (i) =>
          String(i.wh || "").trim() === wh &&
          i.code === r.code && i.variant === r.variant && i.size === r.size
      )
      .sort((a, b) => (Number(b.stock) || 0) - (Number(a.stock) || 0));
  };

  /** 排序键：el-table 的 sort-by 只接受字符串，用补零让数字按大小排 */
  const pwSortKey = (wh: string, row: unknown) =>
    String(pwAt(wh, row) ?? -1).padStart(8, "0");

  /** 帕沃尔在途 = 两仓「代发途中」之和 */
  const pwTransit = (row: unknown) =>
    (pwTransitAt("加州3仓", row) || 0) + (pwTransitAt("kansas仓", row) || 0);

  const pwSortKeyBy = (field: "transit", row: unknown) =>
    String(field === "transit" ? pwTransit(row) : 0).padStart(8, "0");

  /**
   * 「帕沃尔在途」列悬浮 = 一张小表：参考单号 / 日期 / 件数 / 仓库。
   *
   * ⚠ 2026-11-04 用户反馈"这排版看不懂"：原来是四个值用 `·` 串成一行，
   * 而且 Kansas 仓有些「参考单号」其实是 **20 位的快递/监管号**
   * （如 96310913502…），串在一起完全读不出来。现在改成：
   *   · 表格对齐（单号 / 日期 / 件数 / 仓），一眼能对号；
   *   · 超长单号**截断显示**（保留后 8 位），完整值放 title 里，鼠标停上去能看全；
   *   · 按日期倒序，最多 8 条，超出提示还有几条。
   */
  const pwTransitTip = (row: unknown) => {
    const t = pwTransit(row);
    const all: PwRefItem[] = [];
    // ⚠ 用 transitMap（代发途中那批），不是 map（代发库存那批）——
    //   两者是两批不同的货，混用会显示成错误的单号。
    // ⚠ 2026-11-04 用户报错：同一个「款-套系-尺码」在帕沃尔有**多个 Fnsku**
    //   （不同店铺前缀 BH-/BK-/BS-…，各自一行），原来把它们的单号直接拼起来，
    //   于是同一个 144503067 出现两次。这里按「单号」去重，件数取最大值
    //   （同一单号在 2 个 Fnsku 下各记一份，不代表货有两份）。
    const byRef = new Map<string, PwRefItem>();
    seenPwFnskus(row).forEach((fn) => {
      for (const it of refs.value.transitMap?.[fn] || []) {
        const prev = byRef.get(it.ref);
        if (!prev) byRef.set(it.ref, { ...it });
        else prev.qty = Math.max(prev.qty, it.qty);
      }
    });
    all.push(...byRef.values());
    if (!all.length) {
      return t
        ? `<b>${num(t)}</b> 件在途<br><span style="color:#94a3b8">这批还没抓到入库单号，稍后同步</span>`
        : "0 件在途";
    }
    // 日期倒序（新单在上），日期取入库时间的前 10 位
    all.sort((a, b) => String(b.in || "").localeCompare(String(a.in || "")));
    const show = all.slice(0, 8);
    const cell = "padding:2px 8px;white-space:nowrap;";
    // 渠道列：帕沃尔系统里没有，来自金山「2026发货申请表」（用户 2026-11-05 要求）
    const head =
      `<tr style="color:#94a3b8"><td style="${cell}">参考单号</td>` +
      `<td style="${cell}">渠道</td>` +
      `<td style="${cell}">日期</td><td style="${cell}text-align:right">件数</td>` +
      `<td style="${cell}">仓</td></tr>`;
    const body = show
      .map((it) => {
        const full = String(it.ref || "");
        // 非业务单号（20 位快递/监管号）只显示后 8 位并淡化，一长串读者根本看不懂
        const fake = it.isRef === false || full.length > 12;
        const shown = fake ? "…" + full.slice(-8) : full;
        const st = fake ? `${cell};color:#94a3b8` : cell;
        const chan = channel.value.map[full] || "";
        const chanStyle = chan
          ? `${cell};color:#16a34a;font-weight:600`
          : `${cell};color:#94a3b8`;
        return (
          `<tr><td style="${st}" title="${full}">${shown}</td>` +
          `<td style="${chanStyle}">${chan || "—"}</td>` +
          `<td style="${cell}">${String(it.in || "—").slice(0, 10)}</td>` +
          `<td style="${cell}text-align:right">${num(it.qty)}</td>` +
          `<td style="${cell}">${(it.wh || "").replace("仓", "")}</td></tr>`
        );
      })
      .join("");
    const more =
      all.length > 8
        ? `<div style="color:#94a3b8;padding-top:2px">…另有 ${all.length - 8} 条</div>`
        : "";
    return (
      `<div style="font-size:12px">在途合计 <b>${num(t)}</b> 件` +
      `（${all.length} 个单号）</div>` +
      `<table style="margin-top:4px;border-collapse:collapse;font-size:12px">${head}${body}</table>` +
      more
    );
  };

  /**
   * 「在途」（总在途）列的悬浮提示（2026-11-11 用户要求）。
   *
   * 用户原话：「把帕沃尔的在途数量加到一列去即在途那一列汇总成总在途，
   * 然后在总在途鼠标悬浮只显示图二显示的帕沃尔的单号信息」。
   * 所以悬浮正文就是 `pwTransitTip()` 那张帕沃尔参考单号表，
   * 上面只多一行汇总说明：总在途 = 恒信在途 + 帕沃尔代发途中。
   */
  const transitTip = (row: unknown) => {
    const r = row as { transit?: number };
    const nine = Number(r.transit) || 0;
    const pw = Number(pwTransit(r)) || 0;
    const head =
      `<div style="font-size:12px;margin-bottom:2px">` +
      `总在途 <b>${num(nine + pw)}</b> 件 = 恒信 ${num(nine)} + 帕沃尔 ${num(pw)}</div>`;
    const body = pwTransitTip(row);
    // 帕沃尔没有在途时 body 只是一句「0 件在途」，别把它当成"帕沃尔的单号表"露出
    return head + (pw > 0 ? body : `<div style="color:#94a3b8;font-size:12px">帕沃尔无在途单号</div>`);
  };

  /** 在途列排序键（总在途，补零） */
  const transitSortKey = (row: unknown) => {
    const r = row as { _transit?: number };
    const v = r._transit != null ? r._transit : (Number((row as { transit?: number }).transit) || 0);
    return String(Math.round(Number(v) || 0)).padStart(9, "0");
  };

  /** 这一行在帕沃尔两个仓的 Fnsku 列表（取参考单号用） */
  const seenPwFnskus = (row: unknown) => {
    const out: string[] = [];
    for (const wh of ["加州3仓", "kansas仓"]) {
      for (const fn of pwFnskuAll(wh, row)) {
        if (!out.includes(fn)) out.push(fn);
      }
    }
    return out;
  };

  /**
   * 帕沃尔某仓「代发库存」数字的悬浮提示 —— ⚠ 2026-11-06 用户要求：
   * 悬浮要能看到这个数字对应的 **Fnsku**（数据来自帕沃尔库存链接 stock.php?act=list），
   * 所以这里列一张 Fnsku 小表：Fnsku / SKU / 代发库存 / 代发途中。
   *
   * 同一个「款-套系-尺码」在帕沃尔常有多个 Fnsku（不同店铺前缀 BH-/BK-/BS-…），
   * 每个 Fnsku 各有库存，本列显示的是它们的合计，表格逐行摊开便于去帕沃尔对账。
   */
  const pwTip = (row: unknown, wh: string) => {
    const r = row as { code?: string; variant?: string; size?: string };
    const v = pwAt(wh, row);
    const detail = pwDetail(wh, row);
    const cell = "padding:2px 8px;white-space:nowrap;";
    const head = `<tr style="color:#94a3b8"><td style="${cell}">Fnsku</td>` +
      `<td style="${cell}">帕沃尔 SKU</td>` +
      `<td style="${cell}text-align:right">代发库存</td>` +
      `<td style="${cell}text-align:right">代发途中</td></tr>`;
    const body = detail
      .map((d) => {
        const stock = Number(d.stock) || 0;
        const tr = Number(d.transit) || 0;
        return `<tr><td style="${cell};font-family:ui-monospace,monospace">${d.fnsku || "—"}</td>` +
          `<td style="${cell};color:#94a3b8">${d.sku || "—"}</td>` +
          `<td style="${cell}text-align:right;font-weight:600">${num(stock)}</td>` +
          `<td style="${cell}text-align:right;color:${tr ? "#d97706" : "#94a3b8"}">${num(tr)}</td></tr>`;
      })
      .join("");
    const tail = v == null
      ? `<div style="color:#94a3b8;margin-top:4px">该仓没有这个 SKU（或已零库存被过滤）</div>`
      : `<div style="margin-top:4px;color:#94a3b8">合计 <b style="color:#0f766e">${num(v)}</b> 件` +
        (detail.length > 1 ? `（${detail.length} 个 Fnsku 之和）` : "") + `</div>`;
    const note = wh === "加州3仓"
      ? "领星 14450（帕沃尔）已停用，加州3 以帕沃尔库存页为准"
      : "领星是把各仓汇总的，这里单看 Kansas 仓";
    return `<div style="font-weight:600">帕沃尔 ${wh} · ${codeShow(r.code)}-${r.variant || ""}-${r.size || ""}` +
      `<span style="color:#94a3b8;font-weight:400"> · ${note}</span></div>` +
      (detail.length
        ? `<table style="margin-top:4px;border-collapse:collapse;font-size:12px">${head}${body}</table>`
        : "") +
      tail;
  };

  const num = (v?: number | null) =>
    v == null ? "—" : Math.round(Number(v)).toLocaleString("zh-CN");

  /**
   * 「总库存」= 恒信可用 + 帕沃尔加州3 + 帕沃尔 Kansas（三者都是"现在能发出去的货"）。
   *
   * 用户 2026-11-05 提出、2026-11-06 再次强调：**不是领星导出的那个总库存**。
   * 后端已按同一口径算好（stock-track.json 的 lxTotal = 恒信可用 + 两仓代发库存），
   * 这里再算一遍是为了页面自洽 —— 两边公式必须一致，改一处要同步另一处。
   */
  const grandTotal = (row: unknown) => {
    const r = asRow(row);
    return (Number(r.avail) || 0) + (Number(r._ca3) || 0) + (Number(r._ks) || 0);
  };

  /** 排序键：el-table 的 sort-by 只认字符串，补零让数字按大小排 */
  const grandTotalKey = (row: unknown) =>
    String(Math.round(grandTotal(row))).padStart(9, "0");

  /** 「总库存」的悬停：把三个加数摊开，方便对账 */
  const grandTotalTip = (row: unknown) => {
    const r = asRow(row);
    return [
      `总库存 ${num(grandTotal(row))} 件 = 恒信可用 + 帕沃尔两仓现货`,
      `  恒信可用 ${num(r.avail)}`,
      `  帕沃尔 加州3 ${num(r._ca3 ?? 0)}`,
      `  帕沃尔 Kansas ${num(r._ks ?? 0)}`,
      `（领星导出的 totalAmount ${num(r.total)} 不是这个口径，别拿它对账）`,
    ].join("\n");
  };

  // ---------------------------------------------------------------- 补货 / 预售
  // 用户 2026-11-05：按「总库存 + 7天日均」算要补多少；按「恒信在途 7 天内能不能上架」判预售。
  /** 目标覆盖天数（与预售/加库存口径一致） */

  /**
   * 这一行的在途入库单（只取**恒信**账号 LM739 —— 用户口径「根据恒信在途」）。
   * 数据来自 linxing-inbound.json（map: `款号|套系|尺码` → 入库单），
   * 到架日优先用 shipment-track.json 的 predictedShelf。
   */
  const shipmentOf = (r: any) => {
    const key = [r.code, r.variant, r.size].filter(Boolean).join("|");
    return inboundMap.value[key] || [];
  };

  /** 头程跟踪的到架日索引：{入库单号: predictedShelf || expectedDate} */
  const etaByInbound = computed(() => {
    const out: Record<string, string> = {};
    for (const t of shipment.value.rows || []) {
      const no = String(t.inboundNo || "").trim();
      if (!no) continue;
      const eta = String(t.predictedShelf || t.arriveDate || t.expectedDate || "").slice(0, 10);
      if (eta) out[no] = eta;
    }
    return out;
  });

  /**
   * `款号|套系|尺码` → 在途入库单（只取**恒信** LM739，用户口径「根据恒信在途」）。
   * 到架日优先用头程跟踪的 predictedShelf，没有就退回领星 expected。
   */
  const inboundMap = computed(() => {
    const out: Record<string, { no: string; qty: number; eta: string }[]> = {};
    const map = (inbound.value.map || {}) as unknown as Record<string, any[]>;
    for (const [key, arr] of Object.entries(map)) {
      const list: { no: string; qty: number; eta: string }[] = [];
      for (const o of arr || []) {
        const no = String(o.no || "").trim();
        const qty = Number(o.inbound ?? o.qty ?? 0) || 0;
        if (!no || qty <= 0) continue;
        const eta = etaByInbound.value[no] || String(o.expected || "").slice(0, 10);
        list.push({ no, qty, eta });
      }
      if (list.length) out[key] = list;
    }
    return out;
  });
  /** 帕沃尔某仓的代发库存合计 / 有货 SKU 数（统计卡用） */
  const pwWhSum = (wh: string) =>
    (pw.value.items || [])
      .filter((i) => String(i.wh || "").trim() === wh)
      .reduce((s, i) => s + (Number(i.stock) || 0), 0);
  const pwWhHas = (wh: string) =>
    (pw.value.items || []).filter(
      (i) => String(i.wh || "").trim() === wh && (Number(i.stock) || 0) > 0
    ).length;

  /** 十部的仓库名太长，表里只留能区分的短名 */
  const shortWh = (w: string) => {
    const s = String(w || "");
    if (s.includes("ZOO") || s.includes("⑥")) return "恒信美西";
    const tail = s.includes("·") ? (s.split("·").pop() || s) : s;
    return tail.replace(/仓$/, "");
  };

  // ---------------------------------------------------------------- 汇总
  const stats = computed(() => {
    const d = data.value;
    const accts = d.accounts.map((a) => `${a.label} ${a.ok ? a.rows + " 行" : "失败"}`).join(" / ");
    return [
      {
        label: "领星总库存",
        value: num(d.totalQty),
        hint: `${accts || "领星全部仓库"}（totalAmount，非页面总库存口径）`,
        color: "#0f766e",
      },
      { label: "可用库存", value: num(d.availQty), hint: "可立即发", color: "#2563eb" },
      { label: "明细行数", value: num(d.total), hint: "账号×SKU×仓库", color: "#7c3aed" },
      {
        label: "帕沃尔 加州3",
        value: num(pwWhSum("加州3仓")),
        hint: `${pwWhHas("加州3仓")} 个 SKU 有货（领星 14450 已停用，改看这里）`,
        color: "#0891b2",
      },
      {
        label: "帕沃尔 Kansas",
        value: num(pwWhSum("kansas仓")),
        hint: `${pwWhHas("kansas仓")} 个 SKU 有货`,
        color: "#16a34a",
      },
      {
        label: "仓库数",
        value: `${d.warehouses.length}`,
        hint: d.warehouses.map(shortWh).join(" / ") || "—",
        color: "#64748b",
      },
    ];
  });

  // ---------------------------------------------------------------- 过滤
  /**
   * 尺码排序键（XS→S→M→L→XL→XXL→3XL…）。
   *
   * 用户 2026-11-04：搜某个款时希望按 S/XS → XXL 的顺序排，而不是乱序。
   * 直接按字符串排会得到 "L, M, S, XL, XXL, XS"，所以给每个行算一个数字键，
   * 页面用隐藏的 sizeOrder 列做默认排序（el-table 自己按数字排）。
   * 认不出的尺码（空格 / "0" / 自由尺码）排最后，按原字符串兜底。
   */
  const SIZE_ORDER = [
    "XXS", "2XS", "XS", "S", "M", "L", "XL", "XXL", "2XL", "3XL", "XXXL",
    "4XL", "5XL", "6XL",
  ];
  const sizeOrder = (size: string) => {
    const s = String(size || "").trim().toUpperCase();
    const i = SIZE_ORDER.indexOf(s);
    return i >= 0 ? i : SIZE_ORDER.length;
  };

  /**
   * 「按产品」视图分页（用户 2026-11-04 决定：分页代替虚拟滚动）。
   *
   * 为什么：虚拟滚动下每行只在进入视口时才创建，悬停提示（tooltip）要等
   * 滚停后才正常响应，体感"迟滞"；而 900+ 行一次性渲染又会卡首屏。
   * 分页每页 100 行 —— 渲染量固定、tooltip 即点即出，翻页也不需要重新排序。
   */
  const pageSize = ref(100);
  const page = ref(1);

  // 筛选/搜索/排序一变就回到第 1 页，避免停在越界页码上出现空表
  watch([keyword, acctPick, whPick, minQty, view, onlyLowDays], () => {
    page.value = 1;
  });

  const shownPwOnly = ref(true);

  /**
   * 可售天数筛选的阈值（2026-11-09 用户先要 ≤7 天，随后追加 ≤3 天）。
   *
   * 口径与飞书预警群（scripts/goods/notify_stock_days.py）**完全一致**：
   * 可售天数 = 总库存 ÷ 7天日均，≤ N 且日均 > 0。
   * ⚠ 「总库存」就是表里那一列（恒信可用 + 帕沃尔加州3 + Kansas），
   * 不是领星的 totalAmount；改口径要两个文件一起改。
   */
  /**
   * 可售天数 = 总库存 ÷ 7天日均，**精确算、不要先四舍五入**。
   * ⚠ 2026-11-09 踩过：`Math.round(x*10)/10` 会把 0.143 天的第 9 部分（如 1÷0.1）
   * 抹成 7.0 造成筛选结果自相矛盾；这里只在**展示**时保留一位小数。
   */
  const daysOf = (r: {
    daily?: number | null;
    avail?: number;
    _ca3?: number | null;
    _ks?: number | null;
  }) => {
    const daily = Number(r.daily) || 0;
    if (daily <= 0) return null;
    const total = (Number(r.avail) || 0) + (Number(r._ca3) || 0) + (Number(r._ks) || 0);
    return total / daily;
  };
  /** 这一行总库存（三项相加），与 grandTotal() 同义，但入参只要原始字段 */
  const totalOf = (r: { avail?: number; _ca3?: number | null; _ks?: number | null }) =>
    (Number(r.avail) || 0) + (Number(r._ca3) || 0) + (Number(r._ks) || 0);

  /**
   * 每个档位各有多少行（按钮上的数字）。
   * ⚠ 必须从 `merged`（全量）算，不能从 `shown`（已筛）算 —— 否则选中 3 天后，
   * 7 天档会显示成"3 天内的行数"，看着像统计错了（2026-11-09 用户反馈）。
   */
  const lowCounts = computed<Record<number, number>>(() => {
    const out: Record<number, number> = {};
    for (const d of LOW_DAYS_OPTIONS) out[d] = 0;
    for (const r of merged.value) {
      const d = daysOf(r);
      if (d == null) continue;
      for (const th of LOW_DAYS_OPTIONS) if (d <= th) out[th]++;
    }
    return out;
  });

  /** 表内「可售天数」标红的阈值：只要开了筛选就按选中档位，否则按最宽松的一档（7 天） */
  const redDays = computed(() => onlyLowDays.value || Math.max(...LOW_DAYS_OPTIONS));

  const lowDaysTip =
    "可售天数 = 总库存（恒信可用 + 帕沃尔加州3 + Kansas）÷ 7天日均；" +
    "点一下只看该档，再点取消。与飞书库存预警群同一口径";

  const daysTip =
    "可售天数 = 总库存 ÷ 7天日均。总库存 = 恒信可用 + 帕沃尔加州3 + Kansas；" +
    "≤7 天标红（与飞书预警群同口径）";

  const filtered = computed<LinxingItem[]>(() => {
    const kw = keyword.value.trim().toLowerCase();
    const rows = data.value.items
      .filter((i) => {
        if (acctPick.value && i.acct !== acctPick.value) return false;
        if (whPick.value && i.wh !== whPick.value) return false;
        if (minQty.value > 0 && i.total < minQty.value) return false;
        if (!kw) return true;
        return [i.productName, i.code, i.variant, i.size, i.sku, i.wh]
          .some((t) => String(t || "").toLowerCase().includes(kw));
      })
      .map((i) => ({ ...i, sizeOrder: sizeOrder(i.size) } as LinxingItem));

    // ── 帕沃尔独有的**尺码**补进来（领星没有、但加州3/Kansas 有货）──
    // 只在没选账号（或选了帕沃尔）时补；关键词同时匹配「款-套系-尺码」，
    // 这样搜 204203-4SetA 就能看到 XL 这一行，而不是被悄悄吞掉。
    //
    // ⚠ 2026-11-20 用户反馈：「202504 哪来的 5SetC / 5SetD？我们十部没有这两个变体」。
    //   原来只按「款-套系-尺码」判重，于是帕沃尔里**整套变体多出来**的 SKU
    //   （BN-/BV- 这些别的渠道的货）也被当成"领星缺的尺码"补进领星页。
    //   现在收紧成：**款号+套系 必须先在领星里存在**，才允许补它缺的尺码；
    //   整条变体在领星里没有的，一律不补（避免出现根本不存在的变体）。
    if (shownPwOnly.value && (!acctPick.value || acctPick.value === "pw")) {
      const seen = new Set(rows.map((i) => rowKeyOf(i)));
      const lxPairs = new Set(
        data.value.items.map((i) => `${i.code}|${i.variant}`)
      );
      const lxCodes = new Set(data.value.items.map((i) => i.code));
      for (const [key, byWh] of pwRowIndex.value) {
        if (seen.has(key)) continue;
        const [code, variant, size] = key.split("|");
        // ⚠ 2026-12-02 用户反馈：「203614-3B 帕沃尔明明有 20 件，面板搜不到」。
        //   上一版的规则是「领星有这款、但没有这个套系 ⇒ 不补」，
        //   把 203614-3B 这种「只在帕沃尔有、领星完全没建」的套系也挡掉了 ——
        //   而领星页的口径就是「恒信 + 帕沃尔」，帕沃尔有货就必须出现。
        //   收紧成：只挡**别的渠道的变体**（同一个套系在领星属于别家前缀时才会出现），
        //   这里无法可靠判断，所以默认**全补**；v-if 由 stock>0 兜住。
        const name = `${code}-${variant}-${size}`;
        if (kw && !`${name} ${code} ${variant} ${size}`.toLowerCase().includes(kw)) continue;
        const stock = Object.values(byWh).reduce((s, v) => s + v, 0);
        if (stock <= 0) continue;
        rows.push({
          acct: "", acctLabel: "帕沃尔", acctShort: "pw", wh: "", whCode: "",
          sku: "", productName: name, code, variant, size,
          sizeOrder: sizeOrder(size),
          total: 0, avail: 0, lock: 0, transit: 0, box: 0, fbaReturn: 0,
          stockType: null, operateTime: "",
        } as LinxingItem);
      }
    }
    return rows;
  });

  /**
   * 产品名 —— **原样显示，一个字符都不删**（用户 2026-11-13 明确要求）。
   *
   * 2026-11-11 曾按「把店铺前缀删掉」剥掉最前面那段（BH-/BS2-/BE2-…），
   * 结果和帕沃尔/恒信仓里的产品名对不上：
   *   库里 `BE2-3040A-1B-S` → 页面显示 `3040-1B`（店铺前缀 + 款号末尾的 A 都没了）。
   * 用户原话：「款号前的英文 / 款号后的英文都不能省略」。
   *
   * ⇒ 现在直接返回仓库里的原名 `productName`，不做任何裁剪。
   *   （列宽不够时 el-table 自己会截断显示，鼠标悬停可看全 — 那是显示层面，不改数据。）
   */
  const stripShopPrefix = (name: string) => String(name || "");

  /** el-table 插槽给的是宽类型（有时被推断成 never），统一收窄成 Row */
  const asRow = (row: unknown) => row as Row;

  type Row = LinxingItem & {
    _whs?: { wh: string; total: number }[];
    /** 预先算好的帕沃尔加州3 代发库存（null = 没有这个 SKU） */
    _ca3?: number | null;
    /** 预先算好的帕沃尔 Kansas 代发库存 */
    _ks?: number | null;
    /** 预先算好的帕沃尔两仓在途合计 */
    _pwT?: number;
    /*
     * ⚠ 2026-11-07 用户反馈「搜索框输入款号会卡顿」：
     * 模板里每个格子渲染时要现调 grandTotalTip()/pwTip()/pwTransitTip()，这几个函数
     * 都要遍历 pw-stock 1285 行、拼 HTML 字符串 —— 每打一个字就重排 100 行 × 6 个格子，
     * 成千上万次字符串拼接，主线程直接堵住。现在全部在 shown 里一次算好，
     * 模板只读字段（悬浮内容是在行对象上预先拼好的字符串）。
     */
    /** 「总库存」显示值（已 toLocaleString） */
    _gt?: string;
    /** 「总库存」悬浮说明 */
    _gtTip?: string;
    /** 帕沃尔两仓代发库存 / 在途的显示值 */
    _ca3S?: string;
    _ksS?: string;
    _pwTS?: string;
    /** 总在途 = 恒信在途 + 帕沃尔两仓代发途中（2026-11-11 用户要求合成一列） */
    _transit?: number;
    _transitS?: string;
    _transitTip?: string;
    /** 帕沃尔两列、在途列的悬浮说明（HTML） */
    _ca3Tip?: string;
    _ksTip?: string;
    _pwTTip?: string;
    /** 预先算好的外链：在途 → 头程跟踪 / 帕沃尔核对 / 查产品用的 SKU */
    _shipHref?: string;
    _pwHref?: string;
    _lxSku?: string;
    /** 可售天数 = 总库存 ÷ 7天日均（日均 0 时为 null） */
    _days?: number | null;
    /** 产品名去掉店铺前缀后的展示值（用户 2026-11-11 要求删前缀） */
    _pname?: string;
    /** 这一行是「紧贴数据的合计行」（不是真实 SKU，链接/悬浮一律不显示） */
    _isSummary?: boolean;
  };

  /**
   * 行的合并键 = 「款号|套系|尺码」三元组（解析不出时退回原始产品名）。
   *
   * ⚠ 2026-11-04 修：原来按 productName（领星原始名）合并，而帕沃尔那两列
   * 是另一份数据（pw-stock.json），SKU 前缀跟领星不是一一对应
   * （同一款在帕沃尔还有 BS- / BH- / BS2- / BK- 并存），
   * 于是领星没有、帕沃尔有的尺码永远进不来 ——
   * 典型现象：204203-4SetA 少了 XL（领星确实没这个 XL，只有帕沃尔加州3 有 282 件）。
   * 改成按三元组合并后，帕沃尔独有的尺码会以「总库存 0 / 可用 0、加州3 有数」的行出现。
   */
  const rowKeyOf = (i: {
    code?: string;
    variant?: string;
    size?: string;
    productName?: string;
    sku?: string;
  }) =>
    i.code && i.variant && i.size
      ? `${i.code}|${i.variant}|${i.size}`
      : `name|${i.productName || i.sku || ""}`;

  /**
   * 排序：**先按「产品」分组，组内再按尺码 XS→XXL**。
   *
   * ⚠ 2026-11-04（用户第三次纠偏）：光按「款号→套系→尺码」排还不够稳 ——
   * 表格点过「尺码」表头后，el-table 会按那一列整体重排，于是 4SetA 和 4SetC
   * 变成 S/S、M/M、L/L 交错（用户截图正是这个）。现在的做法：
   *   ① 用「款号+套系」拼成 _product，作为**产品分组键**，组间按它排；
   *   ② 组内按 _sizeKey 排（XS→XXL）；
   *   ③ 表格默认按 _product 排序，点表头排序时**永远先比较 _product**，
   *      所以无论怎么点，同一个产品的尺码都不会被拆开。
   */
  const PICK_CN = new Intl.Collator("zh-CN", { numeric: true, sensitivity: "base" });

  /**
   * 「按产品」**合并 + 排序 + 预计算**后的全量行（不含可售天数筛选）。
   *
   * ⚠ 2026-11-09 用户反馈「点 3 天后 7 天按钮的数字也变成 43」：
   * 原来筛选写在 `shown` 里，而按钮计数又是从 `shown` 算的 ——
   * 本身踩自己的输出，选了 3 天后 7 天档自然只剩 43 行。
   * 现在把「合并（merged）」和「筛选（shown）」拆开，计数一律从 merged 算。
   */
  const merged = computed<Row[]>(() => {
    if (view.value !== "product") return filtered.value as Row[];
    const map = new Map<string, Row & { _acctQty: Record<string, number>; _whMap: Record<string, number> }>();
    for (const i of filtered.value) {
      const key = rowKeyOf(i);
      let r = map.get(key);
      if (!r) {
        r = {
          ...i,
          total: 0, avail: 0, lock: 0, transit: 0, box: 0, fbaReturn: 0,
          _acctQty: {}, _whMap: {},
        };
        map.set(key, r);
      }
      r.total += i.total;
      r.avail += i.avail;
      r.lock += i.lock;
      r.transit += i.transit;
      r.box += i.box;
      r.fbaReturn += i.fbaReturn;
      r._acctQty[i.acct] = (r._acctQty[i.acct] || 0) + i.total;
      if (i.wh) r._whMap[i.wh] = (r._whMap[i.wh] || 0) + i.total;
    }

    return [...map.values()]
      .map((r) => ({
        ...r,
        // 产品分组键：款号 + 套系（解析不出三元组时退回产品名）
        _product: r.code ? `${codeShow(r.code)} ${r.variant}`.trim() : String(r.productName || ""),
        _sizeKey: String(r.sizeOrder ?? 99).padStart(3, "0"),
        _whs: Object.entries(r._whMap)
          .map(([wh, total]) => ({ wh, total }))
          .sort((x, y) => y.total - x.total),
      }))
      .sort(
        (a, b) =>
          PICK_CN.compare(a._product, b._product) || PICK_CN.compare(a._sizeKey, b._sizeKey)
      )
      .map((r) => {
        // ⚠ 2026-11-04 性能：模板里每个格子要调 pwAt() 2~3 次（判空/判>0/取值），
        // 一页 100 行 × 多列就是上千次 Map 查找 + 对象解构，首屏出现 861ms 长任务。
        // 这里一次性算好挂到行上，模板直接读字段。
        const row = r as Row;
        row._ca3 = pwAt("加州3仓", row);
        row._ks = pwAt("kansas仓", row);
        row._pwT = pwTransit(row);
        // ⚠ 2026-11-07：显示值 + 悬浮内容也在这里算好（模板里现算会造成输入卡顿）
        row._gt = num(grandTotal(row));
        row._gtTip = grandTotalTip(row);
        row._ca3S = num(row._ca3);
        row._ksS = num(row._ks);
        row._pwTS = num(row._pwT);
        row._ca3Tip = pwTip(row, "加州3仓");
        row._ksTip = pwTip(row, "kansas仓");
        row._pwTTip = pwTransitTip(row);
        // 总在途 = 恒信在途 + 帕沃尔两仓代发途中（用户 2026-11-11：并成一列）
        row._transit = (Number(row.transit) || 0) + (Number(row._pwT) || 0);
        row._transitS = num(row._transit);
        row._transitTip = transitTip(row);
        // 可售天数（= 总库存 ÷ 7天日均），「库存不足 N 天」筛选和列尾提示都用它
        row._days = daysOf(row);
        // 产品名去掉店铺前缀（BH-/BS2-/BLA- …），只影响显示
        row._pname = stripShopPrefix(String(row.productName || ""));
        return decorateLink(row);
      });
  });

  /** 真正渲染的行 = merged 再按「可售 ≤N 天」档位筛一层（0 = 不筛） */
  const shown = computed<Row[]>(() => {
    const th = onlyLowDays.value;
    if (!th) return merged.value;
    return merged.value.filter((r) => r._days != null && r._days <= th);
  });

  /**
   * 款号展示名 —— **原样输出，不做任何改写**（用户 2026-11-13 明确要求）。
   *
   * 曾经这里有一张别名表 `{"3040": "3040A"}`（2026-11-06 加），把 3040 显示成 3040A；
   * 结果是同一个「款+套系+尺码」在页面上一会儿叫 3040、一会儿叫 3040A，
   * 和帕沃尔/恒信仓里的产品名对不上（用户截图：库里是 `BE2-3040A-1B-S`，
   * 页面却显示 `3040-1B`，款号后的 `A` 被吃掉）。
   *
   * 现在的规则只有一条：**显示仓库里怎么写的，就怎么显示**，
   * 款号前的英文、款号后的英文一个字母都不删、不改。
   * 保留成函数只是为了让调用点不用改（外部跳转关键词也走它）。
   */
  const codeShow = (code?: string) => String(code || "");

  /**
   * 一行统一的搜索关键词 = 「款号-套系-尺码」。
   *
   * 三处外链（查产品 / 帕沃尔查库存 / 在途跳货件）都用它，保证口径一致。
   * code 为空时从原始 SKU 按 `-` 切后三段兜底（**绝不能取页面截断显示的产品名**，
   * 那会变成 `2-4SetA-S`，2026-11-04 踩过）。
   */
  const rowKeyword = (row: unknown) => {
    const r = row as {
      code?: string;
      variant?: string;
      size?: string;
      sku?: string;
      productName?: string;
    };
    if (r.code && r.variant && r.size) {
      return `${codeShow(r.code)}-${r.variant}-${r.size}`;
    }
    // 兜底：从原始 SKU / 产品名里切出「款号-套系-尺码」。
    // ⚠ 2026-11-13：以前是 `slice(-3)`，遇到款号里含 `-` 的（`102701-5SetB`、
    //   `1028-5SetC-LBH-1028`）会切错。现在先剥掉**店铺前缀**（不含 3 位以上数字的段），
    //   再剥最后两段（套系、尺码），剩下的全部原样拼回款号 —— 款号里的字母/连字符一个不丢。
    const raw = String(r.sku || r.productName || "");
    const parts = raw.split("-").filter(Boolean);
    if (parts.length < 3) return raw;
    let i = 0;
    while (i < parts.length - 3 && "".concat(parts[i]).replace(/[^0-9]/g, "").length < 3) i++;
    return parts.slice(i).join("-");
  };

  /** 可售天数展示（一位小数；null → —） */
  const daysShow = (d?: number | null) => (d == null ? "—" : d.toFixed(1));

  /**
   * 合计行的日均列（3/7/14 天）：`tableData` 里已经把各行相加放进了
   * `daily` / `daily3` / `daily14`，这里只负责格式化（合计行不走悬停说明）。
   */
  const dailySumS = (row: unknown, key: "daily" | "daily3" | "daily14" = "daily") => {
    const d = (row as Record<string, number | null | undefined>)[key];
    return d == null ? "—" : Number(d).toFixed(1);
  };

  /**
   * 「7天日均」的悬停说明 —— 必须写清来源，否则对不上时代码和人各说一套。
   * 2026-11-11 起来源是「十部半托管库存管理表 · 总销售表 · 最近7天日均」。
   */
  const dailyTip = (row: unknown) => {
    const r = row as { daily?: number | null };
    if (r.daily == null) {
      return "十部库存表里没有这个「款号-套系-尺码」的最近7天日均（缺数据≠0）";
    }
    return (
      `来源：十部半托管库存管理表「总销售表」的「最近7天日均」\n` +
      `按「款号-套系-尺码」把各店铺（TM-BH / TM-BEL / SHEIN-BS / TK-TSA …）相加 = ${r.daily.toFixed(2)} 件/天\n` +
      `文件：D:\\together\\Inventory table 里最新的那份（取数时间见页面底部）`
    );
  };
  /** 可售天数排序列：没有销量的行排最后 */
  const daysSortKey = (row: unknown) => {
    const d = (row as Row)._days;
    return String(d == null ? 9999 : Math.round(d * 10)).padStart(6, "0");
  };

  /**
   * 「查产品」= 恒信在领星的**产品库存页** `https://oms.xlwms.com/report/stock`。
   *
   * ⚠ 2026-11-04 用户实测纠正：这页的 `searchKey` **只按 SKU 匹配**，
   *   传「款号-套系-尺码」（204203-4SetA-L）筛不出东西；要传**领星 SKU**
   *   （如 D14460JZCFT，就是页面上「SKU」那一列），落地才是那一行。
   *   所以优先用本行的领星 `sku`，没有才退回拼接词。
   */
  const productUrl = (kw: string) =>
    `https://oms.xlwms.com/report/stock?searchKey=${encodeURIComponent(kw)}`;

  /** 这一行的领星 SKU（查恒信产品库存要用它，不是产品名） */
  const lxSku = (row: unknown) => {
    const r = row as { code?: string; variant?: string; size?: string; sku?: string };
    if (r.sku) return String(r.sku);
    if (!r.code) return "";
    // ⚠ 2026-11-07 性能：原来是 data.value.items.find（线性 307 行），
    // 模板里每个「查产品」链接渲染都调一次 —— 改查预建索引。
    return lxSkuIndex.value.get(`${r.code}|${r.variant}|${r.size}`) || "";
  };

  /** 「款号|套系|尺码」→ 领星 SKU（lxSku 用；随 data 变化重建） */
  const lxSkuIndex = computed(() => {
    const m = new Map<string, string>();
    for (const i of data.value.items || []) {
      if (!i.code || !i.variant || !i.size || !i.sku) continue;
      const k = `${i.code}|${i.variant}|${i.size}`;
      if (!m.has(k)) m.set(k, String(i.sku));
    }
    return m;
  });

  /** 点「查产品」：恒信那页只认 SKU，顺手把 SKU 复制到剪贴板 */
  function copyKeyword(row: unknown) {
    const kw = lxSku(row) || rowKeyword(row);
    navigator.clipboard?.writeText(kw).then(
      () => ElMessage.success("已复制 SKU " + kw),
      () => ElMessage.info(kw)
    );
  }

  /** 帕沃尔库存页（带关键词直接搜） */
  const PW_LIST_URL = "https://www.powerwarehouse.net/stock.php?act=list";
  const pwSearchUrl = (kw: string) =>
    `${PW_LIST_URL}&keywords=${encodeURIComponent(kw)}`;

  /**
   * 「在途」列跳头程跟踪：带这一行的「款号-套系-尺码」。
   *
   * ⚠ 2026-11-04 第五轮定位：截图里搜的是 `2-4SetA-S` —— 不是「款号截断」，
   * 而是这一行的 code 为空时兜底取了 productName，而 productName 在**表格里
   * 被 el-table 截断显示**（`2-4SetA-S` 是 `BS2-204002-4SetA-S` 的可视尾部）。
   * 现在兜底改为**从原始 SKU 里按 - 分段取**，并且校验拼出来的词至少含 3 位数字，
   * 不满足就退回产品名的完整值（不截断）。
   */
  const shipmentUrl = (row: unknown) => {
    const r = row as {
      code?: string;
      variant?: string;
      size?: string;
      sku?: string;
      productName?: string;
    };
    // ① 正常路径：款号/套系/尺码都有 → 直接拼（款号原样，不再做别名改写）
    let kw =
      r.code && r.variant && r.size
        ? `${codeShow(r.code)}-${r.variant}-${r.size}`
        : "";
    // ② 兜底：直接用 rowKeyword —— 它已经能处理「款号里带连字符/字母」的情况，
    //    以前这里又写了一遍 slice(-3)，那会把 `102701-5SetB-S` 切成 `5SetB-S`（少段）。
    if (!kw) kw = rowKeyword(r);
    return `/product/shipment-track?view=all&kw=${encodeURIComponent(kw)}`;
  };

  /**
   * 行内两个外链（查产品 / 帕沃尔查库存）的 URL —— **预先算好**挂到行上。
   *
   * ⚠ 2026-11-07：模板里原来每次渲染都调 shipmentUrl()/pwSearchUrl()/
   * encodeURIComponent()，一页 100 行 × 3 个格子，每打一个字全表重渲染一遍
   * （约 300 个 URL 重新拼 + 编码），这是输入卡顿的主要来源之一。
   */
  type RowLink = {
    _shipHref?: string;
    _pwHref?: string;
    _lxSku?: string;
    /** 产品名去掉店铺前缀后的展示值（用户 2026-11-11 要求删前缀） */
    _pname?: string;
  };

  /** 把三个外链一次性算好挂到行上（形状见 Row 里的 _shipHref / _pwHref / _lxSku） */
  function decorateLink<T extends object>(r: T): T & RowLink {
    const rr = r as T & RowLink & { code?: string; transit?: number };
    rr._lxSku = lxSku(rr) || rowKeyword(rr);
    rr._pwHref = pwSearchUrl(rowKeyword(rr));
    // ⚠ 2026-12-24 用户反馈：全在帕沃尔在途的行点了数字不跳转。
    //   原来只看领星 transit>0；合并行（如 2038-4SetB-XL）领星 transit=0、
    //   帕沃尔 _pwT=847，_shipHref 为空 ⇒ 不渲染 <el-link>，变成灰字不可点。
    //   现在「恒信在途 或 帕沃尔在途 任一 > 0」都生成链接（头程跟踪里两类单号都有）。
    const anyTransit = (Number(rr.transit) || 0) + (Number((rr as { _pwT?: number })._pwT) || 0);
    rr._shipHref = rr.code && anyTransit > 0 ? "#" + shipmentUrl(rr) : "";
    return rr;
  }

  /**
   * 帕沃尔参考单号（点「代发库存」数字弹窗）。
   *
   * 数据来自 pw-refs.json：帕沃尔库存页点数字 → 弹窗
   * `stock.php?act=huojia_log&ck_sku=<Fnsku>&mdck=<仓ID>` 里那张表的「参考单号」，
   * 按 Fnsku 索引（同一个 Fnsku 在两个仓是两个不同入口，分开查）。
   */
  const refs = ref<PwRefsData>({
    generatedAt: "",
    skus: 0,
    rows: 0,
    map: {},
    transitMap: {},
    byWh: {},
    rule: { note: "", source: "" },
  });
  const refsOpen = ref(false);
  const refsTitle = ref("");
  const refsWh = ref("");
  const refsStock = ref(0);
  const refsList = ref<PwRefItem[]>([]);

  /**
   * 该行在指定仓的**全部** Fnsku（弹窗/链接都用它，别用卖家 SKU）。
   *
   * ⚠ 2026-11-04 用户报错：原来只返回**第一个**匹配到的 Fnsku。
   * 同一个「款-套系-尺码」在帕沃尔常有多个店铺 SKU（BH-/BK-/BS-/BLA-… 各一个 Fnsku），
   * 在途可能挂在**没有库存的那个** Fnsku 上（如 1026-3BHW-XXL：
   * BK-R1026 有 56 件现货、BS-R1026 有 30 件在途），只取第一个就漏了在途单号。
   * 现在返回数组，调用方自己合并并按单号去重。
   */
  const pwFnskuAll = (wh: string, row: unknown): string[] => {
    const r = row as { code?: string; variant?: string; size?: string };
    if (!r.code || !r.variant || !r.size) return [];
    const k = wh + "|" + r.code + "|" + r.variant + "|" + r.size;
    return pwFnskuIndex.value.get(k) || [];
  };

  function openRefs(wh: string, row: unknown) {
    const r = row as { code?: string; variant?: string; size?: string };
    refsWh.value = wh;
    refsStock.value = pwAt(wh, row) ?? 0;
    refsTitle.value = `帕沃尔 ${wh} · ${codeShow(r.code)}-${r.variant}-${r.size} · 代发明细`;
    // 合并该行所有 Fnsku 的代发库存单号（按单号去重，件数取最大）
    const byRef = new Map<string, PwRefItem>();
    for (const fn of pwFnskuAll(wh, row)) {
      for (const it of refs.value.map[fn] || []) {
        const prev = byRef.get(it.ref);
        if (!prev) byRef.set(it.ref, { ...it });
        else prev.qty = Math.max(prev.qty, it.qty);
      }
    }
    refsList.value = [...byRef.values()];
    refsOpen.value = true;
  }

  /** 复制单号（点参考单号即复制，方便粘贴去查） */
  async function copyText(t: string) {
    try {
      await navigator.clipboard.writeText(t);
      ElMessage.success(`已复制 ${t}`);
    } catch {
      ElMessage.info(t);
    }
  }

  /**
   * 参考单号 → 运输渠道（美森/以星/盐田）。
   * 帕沃尔系统里没有渠道信息，这份来自金山「2026发货申请表」（用户 2026-11-05 要求）。
   */
  const channel = ref<RefChannelData>({
    generatedAt: "", count: 0, map: {}, raw: {}, rule: { note: "", source: "" },
  } as RefChannelData);

  /** 领星在途入库单（{款|套系|尺码} → 单号列表），用于「在途」列的悬停明细 */
  const inbound = ref<LinxingInboundData>({
    generatedAt: "",
    orders: 0,
    open: 0,
    skus: 0,
    total: {},
    map: {},
    rule: { note: "", source: "" },
  });
  const inboundKey = (row: unknown) => {
    const r = row as { code?: string; variant?: string; size?: string };
    return r.code && r.variant && r.size ? `${r.code}|${r.variant}|${r.size}` : "";
  };

  /**
   * 「在途」悬停说明：直接列出在途落在哪几张入库单。
   * 领星库存接口只给在途件数、不给单号，这份单号表是
   * scripts/goods/fetch_linxing_inbound.py 每天跑一次生成的。
   */
  const inboundTip = (row: unknown) => {
    const t = Number((row as { transit?: number }).transit) || 0;
    const key = inboundKey(row);
    const list = key ? inbound.value.map[key] : undefined;
    if (!t && !list?.length) return "在途 0 件";
    const lines = [`在途 ${num(t)} 件（领星 LM739）`];
    if (list?.length) {
      lines.push("入库单：");
      for (const o of list.slice(0, 8)) {
        lines.push(
          `  ${o.no}  ${o.qty} 件  预计 ${o.expected || "—"}` +
          (o.late ? "  ⚠ 已逾期" : "") + `  ${o.status}`
        );
      }
      if (list.length > 8) lines.push(`  …另有 ${list.length - 8} 张单`);
    } else {
      lines.push(
        inbound.value.generatedAt
          ? "（这份在途没有找到对应的未到齐入库单，可能已在途中转仓/单号未关联）"
          : "（入库单明细还没生成）"
      );
    }
    return lines.join("\n");
  };

  /** 「按产品」表格实际渲染的行 = 排序结果按页切片（每页 100 行） */
  const paged = computed<Row[]>(() => {
    const start = (page.value - 1) * pageSize.value;
    return shown.value.slice(start, start + pageSize.value);
  });

  /** 合计行加个类名（底色/字体区分），真实行不加 */
  const rowClassName = ({ row }: { row: Row }) => (row._isSummary ? "lx-sum-row" : "");

  /**
   * 表格最后一行的**汇总行**（2026-11-11 用户要求，照看板那张「合计」的样子）。
   *
   * 覆盖范围是**当前筛选结果 `shown` 的全部行**（不是当前这一页），
   * 这样「可售 ≤3 天」开着时合计就是那 3 天档的合计 —— 与顶部「命中 N 行」一致。
   * 只有能相加的列给数（总库存 / 恒信可用 / 在途 / 帕沃尔两仓），
   * 日均、可售天数、日期、链接列留空，避免出现「日均 = 各行相加」这种错口径。
   */
  const summaryRow = (param: { columns: { property?: string }[] }) => {
    const cols = param.columns;
    const rows = shown.value;
    const sumOf = (fn: (r: Row) => number) => rows.reduce((s, r) => s + (Number(fn(r)) || 0), 0);
    return cols.map((c) => {
      const p = String(c.property || "");
      if (p === "productName") return `合计（${rows.length} 行）`;
      if (p === "avail") return num(sumOf((r) => r.avail ?? 0));
      if (p === "_ca3") return num(sumOf((r) => (r._ca3 == null ? 0 : r._ca3)));
      if (p === "_ks") return num(sumOf((r) => (r._ks == null ? 0 : r._ks)));
      if (p === "_gt") return num(sumOf((r) => grandTotal(r)));
      if (p === "_transit") return num(sumOf((r) => r._transit ?? 0));
      // 2026-11-16 用户要求补两列汇总：
      //   7天日均 = 各行相加；可售天数 = 总库存合计 ÷ 日均合计（加权，不能相加）
      if (p === "daily") return sumOf((r) => r.daily ?? 0).toFixed(1);
      if (p === "daily3") return sumOf((r) => r.daily3 ?? 0).toFixed(1);
      if (p === "daily14") return sumOf((r) => r.daily14 ?? 0).toFixed(1);
      if (p === "_days") {
        const d = sumOf((r) => r.daily ?? 0);
        return d > 0 ? (sumOf((r) => grandTotal(r)) / d).toFixed(1) : "—";
      }
      // 尺码 / 款号 / 套系 / 链接列留空（相加没有意义）
      return "";
    });
  };

  const totalRows = computed(() => shown.value.length);

  /**
   * 汇总行要不要**紧贴数据**（用户 2026-11-11 第二版）：
   * 「当搜索具体款号-套数时，汇总行应该在数据下面」——不要钉在表格最底部。
   *
   * 做法：结果少（≤ SUMMARY_INLINE_MAX 行）时把合计当成**最后一条数据行**插进来，
   * 它就紧跟最后一行；结果多（要看全量列表）时仍用 el-table 的 `show-summary`
   * 钉在底部 —— 那种场景要的是"整页汇总"，钉底反而好找。
   *
   * ⚠ 分页与「共 N 条」用 `shown`，不是这张插了合计的列表；
   *   合计行带 `_isSummary`，排序时永远排最后（见 sortProduct 的比较函数）。
   */
  const SUMMARY_INLINE_MAX = 60;
  const inlineSummary = computed(
    () => shown.value.length > 0 && shown.value.length <= SUMMARY_INLINE_MAX
  );

  const tableData = computed<Row[]>(() => {
    if (!inlineSummary.value) return paged.value;
    const tokens = {
      avail: 0,
      gt: 0,
      ca3: 0,
      ks: 0,
      transit: 0,
      daily: 0,
      daily3: 0,
      daily14: 0,
    };
    for (const r of shown.value) {
      tokens.avail += Number(r.avail) || 0;
      tokens.gt += Number(grandTotal(r)) || 0;
      tokens.ca3 += Number(r._ca3 ?? 0) || 0;
      tokens.ks += Number(r._ks ?? 0) || 0;
      tokens.transit += Number(r._transit ?? 0) || 0;
      tokens.daily += Number(r.daily) || 0;
      tokens.daily3 += Number(r.daily3) || 0;
      tokens.daily14 += Number(r.daily14) || 0;
    }
    const s = {
      _isSummary: true,
      _pname: `合计（${shown.value.length} 行）`,
      productName: "",
      code: "",
      variant: "",
      size: "",
      total: 0,
      avail: tokens.avail,
      transit: 0,
      lock: 0,
      box: 0,
      fbaReturn: 0,
      // 3/7/14 天日均 = 各行相加；可售天数 = 总库存合计 ÷ 7天日均合计（加权），不是天数相加
      daily: tokens.daily,
      daily3: tokens.daily3,
      daily14: tokens.daily14,
      _gt: num(tokens.gt),
      _ca3: tokens.ca3,
      _ca3S: num(tokens.ca3),
      _ks: tokens.ks,
      _ksS: num(tokens.ks),
      _transit: tokens.transit,
      _transitS: num(tokens.transit),
      _product: "\uffff-summary",
      _sizeKey: "\uffff",
      _days: tokens.daily > 0 ? tokens.gt / tokens.daily : null,
    } as unknown as Row;
    const rows = paged.value.slice();
    rows.push(s);
    return rows;
  });

  /** 翻页/改每页数量后把表格滚回顶部，不然会停在上一页的滚动位置 */
  const tableRef = ref();
  watch([page, pageSize], () => {
    tableRef.value?.setScrollTop?.(0);
  });

  /** 某行的逐账号库存（el-table 插槽给的是宽类型，这里统一收窄） */
  const acctQty = (row: unknown) =>
    ((row as { _acctQty?: Record<string, number> })._acctQty || {}) as Record<string, number>;

  const numSum = (rows: Row[], key: "total" | "avail") =>
    Math.round(rows.reduce((s, r) => s + (Number(r[key]) || 0), 0)).toLocaleString("zh-CN");

  function reset() {
    kwInput.value = "";
    keyword.value = "";
    acctPick.value = "";
    whPick.value = "";
    minQty.value = 0;
    onlyLowDays.value = 0;
    dailyExtra.value = false;
  }
</script>

<style lang="scss" scoped>
  .lx-panel {
    padding-top: 4px;
  }

  .lx-stats {
    margin-bottom: 12px;
  }

  .lx-stat {
    &__label {
      font-size: 12px;
      color: var(--el-text-color-secondary);
    }

    &__value {
      margin: 2px 0;
      font-size: 19px;
      font-weight: 600;
      font-variant-numeric: tabular-nums;
    }

    &__hint {
      font-size: 11px;
      color: var(--el-text-color-placeholder);
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
  }

  .lx-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
    margin-bottom: 8px;

    &__hint {
      font-size: 12px;
      color: var(--el-text-color-secondary);
      white-space: nowrap;
    }
  }

  /*
     「展开 3/14天日均」固定在筛选条**最右侧**：窄屏（笔记本/半屏）时其它控件会换行，
     靠后的按钮容易被挤到看不见的地方（用户 2026-11-11 报「看不到、点不开」）。
     margin-left:auto 让它永远贴右，并且不被 flex-wrap 吞掉。
  */
  .lx-bar__extra {
    margin-left: auto;
    flex: 0 0 auto;
  }

  .lx-count {
    margin-bottom: 8px;
    font-size: 12px;
    color: var(--el-text-color-regular);
  }

  .lx-tip {
    margin-left: 10px;
    font-size: 11px;
    color: var(--el-text-color-placeholder);
  }

  /* 「库存不足 N 天」筛选按钮：开启时标红，计数挂在右上角小圆角标签上 */
  .lx-lows {
    .lx-lows__n {
      display: inline-block;
      min-width: 18px;
      margin-left: 4px;
      padding: 0 5px;
      border-radius: 9px;
      background: rgba(220, 38, 38, 0.12);
      color: #dc2626;
      font-size: 11px;
      line-height: 16px;
      text-align: center;
      font-variant-numeric: tabular-nums;
    }
  }

  .lx-table {
    :deep(.el-table__cell) {
      font-variant-numeric: tabular-nums;
    }
  }

  .lx-dim {
    color: var(--el-text-color-placeholder);
  }

  /* 紧贴数据的合计行（2026-11-11 用户要求）：加底色 + 加粗，跟真实 SKU 行区分开。
     ⚠ 用户第二轮反馈：暗色主题下合计数字几乎看不见 ⇒ 数字单独给高对比色
     （浅底 + 深字反转，或暗底 + 亮色），别只靠加粗。 */
  .lx-table :deep(.lx-sum-row) {
    td {
      background: var(--el-fill-color);
      font-weight: 700;
      border-top: 2px solid var(--el-border-color-darker);
    }

    .lx-sum-cell {
      color: #0a7d5a;
      font-variant-numeric: tabular-nums;
    }
  }

  /*
     「总库存」= 整张表最该被一眼看到的数（2026-11-16 用户要求）。
     做成琥珀色小胶囊：底色 + 描边 + 800 字重 + 略大字号，
     与旁边的蓝色（恒信可用）、绿色（帕沃尔两仓）拉开层次，扫表时先落在这一列。
     暗色主题下换成更亮的琥珀（#fbbf24），否则在深底上发灰。
  */
  .lx-gt {
    display: inline-block;
    min-width: 48px;
    padding: 1px 10px;
    border-radius: 999px;
    background: rgba(217, 119, 6, 0.14);
    box-shadow: inset 0 0 0 1px rgba(217, 119, 6, 0.4);
    color: #b45309;
    font-size: 14.5px;
    font-weight: 800;
    line-height: 20px;
    letter-spacing: 0.2px;
    font-variant-numeric: tabular-nums;
  }

  :global(html.dark) .lx-gt {
    background: rgba(251, 191, 36, 0.18);
    box-shadow: inset 0 0 0 1px rgba(251, 191, 36, 0.5);
    color: #fbbf24;
  }

  /* 产品名可点击复制（2026-11-18 用户要求）：手型变 copy，悬停变主色 + 下划线 */
  .lx-copy {
    cursor: copy;
    border-radius: 3px;

    &:hover {
      color: var(--el-color-primary);
      text-decoration: underline;
      text-underline-offset: 2px;
    }
  }

  /* 「恒信可用」等普通数字：与「查产品 / 查库存」同色（Element 主色），比纯白更易扫读 */
  .lx-num {
    color: var(--el-color-primary);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }

  /*
     「3天/14天日均」隐藏态（默认）：用 v-show 而不是 v-if —— el-table 的列是
     有状态的，v-if 增删列会让后面列的宽度/位置错乱，用户会看到"点了没反应/看不到"。
     这里只把该列**宽度压到 0 并隐藏溢出**，列结构不动。
  */
  .lx-table :deep(.lx-col-hidden) {
    display: none !important;
  }

  /* 「7天日均」表头（2026-11-11 第三版）：两行一起**水平居中**放在格子中间
     （原来右对齐会顶到排序箭头下面，日期被压住看不清）。
     居中对齐的是整块文字，不受排序箭头占位影响；日期再小一号、颜色调淡。
  */
  .lx-daily-head {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    line-height: 1.35;
    text-align: center;

    &__name {
      font-weight: 600;
      font-size: 13px;
    }

    &__date {
      font-size: 11px;
      font-weight: 400;
      color: var(--el-text-color-secondary);
      font-variant-numeric: tabular-nums;
      letter-spacing: 0.2px;
    }
  }

  /* 可售天数 ≤7 天：标红加粗，和「库存不足 7 天」筛选对照 */
  .lx-low {
    color: #dc2626;
    font-weight: 600;  }

  /* 补货数量列已于 2026-11-05 按用户要求删除，样式一并清掉 */

  .lx-warn {
    color: var(--el-color-warning);
    font-weight: 600;
  }

  .lx-acct {
    font-weight: 600;

    &--pw {
      color: #0891b2;
    }

    &--hx {
      color: #a855f7;
    }
  }

  .lx-wh {
    display: inline-block;
    margin-right: 8px;
    font-size: 11.5px;
    color: var(--el-text-color-secondary);
    white-space: nowrap;

    b {
      color: var(--el-text-color-primary);
    }
  }

  /* 帕沃尔两个仓列：与领星账号区分开，用绿色 */
  .lx-pw {    color: #16a34a;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    border-bottom: 1px dashed rgba(22, 163, 74, 0.45);
    cursor: help;
  }

  /* 分页条：紧跟在「按产品」表格下面 */
  .lx-pager {
    margin: 8px 0 4px;
    justify-content: flex-end;
  }

  /* 帕沃尔代发明细弹窗 */
  .lx-refs {
    &__meta {
      margin-bottom: 8px;
      font-size: 12px;
      color: var(--el-text-color-regular);
    }

    &__box {
      font-size: 11.5px;
      color: var(--el-text-color-secondary);
      font-variant-numeric: tabular-nums;
    }

    &__empty {
      padding: 18px 0;
      font-size: 12.5px;
      text-align: center;
      color: var(--el-text-color-placeholder);
    }

    &__tip {
      margin-top: 10px;
      font-size: 11.5px;
      line-height: 1.7;
      color: var(--el-text-color-secondary);
    }
  }

  .lx-rule {
    padding: 10px 12px;
    font-size: 12px;
    line-height: 1.8;
    color: var(--el-text-color-secondary);
    background: var(--el-fill-color-lighter);
    border-radius: 6px;

    p {
      margin: 0 0 2px;
    }
  }

  .lx-acct-tag {
    margin-right: 12px;
  }
</style>
