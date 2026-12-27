<!--
  SHEIN 运营 · 件均反推申报价计算器

  计算口径来自附件《件均反推申报价计算器_简洁联动版_优化包》的 Excel「输入总表」右侧看板。
  纯前端计算，无接口依赖；公式与异常边界在 calculator.ts / calculator.test.ts。

  ⚠ name 必须与路由 name 一致，keepAlive 才能命中。
-->
<template>
  <div class="pr-page app-container">
    <div class="pr-head">
      <div>
        <h2 class="pr-head__title">件均反推申报价计算器</h2>
        <p class="pr-head__desc">
          同一组活动参数下，对比「降申报价」与「保持申报价、只降 SHEIN
          回报率」两条降价路径。修改任一输入，结果即时重算。
        </p>
      </div>
      <div class="pr-head__actions">
        <el-tag type="info" effect="plain" round>参考样例：102105-3件套</el-tag>
        <el-button @click="loadReference">
          <el-icon><RefreshLeft /></el-icon>
          <span>恢复参考样例</span>
        </el-button>
        <el-button @click="clearForm">
          <el-icon><Delete /></el-icon>
          <span>清空输入</span>
        </el-button>
      </div>
    </div>

    <!-- 产品模板：新产品另存命名，旧产品载入后更新 -->
    <el-card shadow="never" class="pr-card pr-tpl-card">
      <template #header>
        <div class="pr-card__head">
          <div class="pr-card__heading">
            <span class="pr-card__bar pr-card__bar--input"></span>
            <span>产品模板</span>
          </div>
          <div class="pr-tpl-headright">
            <el-tag
              :type="templateCloudBadge.type"
              size="small"
              effect="light"
              round
              data-testid="template-cloud-status"
            >
              <el-icon v-if="cloudApiEnabled && cloudState === 'online'">
                <CircleCheckFilled />
              </el-icon>
              {{ templateCloudBadge.text }}
            </el-tag>
            <el-button
              v-if="cloudApiEnabled"
              size="small"
              text
              :loading="templateBusy === 'refresh'"
              :disabled="Boolean(templateBusy) && templateBusy !== 'refresh'"
              data-testid="template-refresh"
              @click="refreshFromCloud(true)"
            >
              <el-icon v-if="templateBusy !== 'refresh'"><Refresh /></el-icon>
              刷新云端
            </el-button>
            <span class="pr-card__hint">
              旧模板载入后改参数 → 更新当前模板；新产品填名称 → 保存为新模板
            </span>
          </div>
        </div>
      </template>
      <div class="pr-tpl-toolbar">
        <div class="pr-tpl-field">
          <label for="pr-template-name">产品名称（新模板自定义）</label>
          <el-input
            id="pr-template-name"
            v-model="productName"
            :disabled="isExistingTemplate || Boolean(templateBusy)"
            :maxlength="TEMPLATE_NAME_MAX_LENGTH"
            placeholder="例如：102105-3件套"
            clearable
            data-testid="template-name"
          />
        </div>
        <div class="pr-tpl-field">
          <label for="pr-template-select">已保存的旧模板（选择即载入）</label>
          <el-select
            id="pr-template-select"
            v-model="selectedTemplateId"
            placeholder="选择旧模板"
            class="pr-tpl-select"
            :disabled="Boolean(templateBusy)"
            data-testid="template-select"
            @change="handleTemplateSelect"
          >
            <el-option
              v-for="tpl in sortedTemplates"
              :key="tpl.id"
              :label="tpl.name"
              :value="tpl.id"
            >
              <div class="pr-tpl-option">
                <span>{{ tpl.name }}</span>
                <small>第{{ tpl.revision }}版</small>
              </div>
            </el-option>
          </el-select>
        </div>
        <div class="pr-tpl-actions">
          <el-button
            :disabled="Boolean(templateBusy)"
            data-testid="template-new"
            @click="startNewTemplate"
          >
            <el-icon><Plus /></el-icon>
            <span>新建模板</span>
          </el-button>
          <el-button
            type="primary"
            :disabled="isExistingTemplate || Boolean(templateBusy)"
            :loading="templateBusy === 'saving'"
            data-testid="template-save-new"
            @click="saveAsNewTemplate"
          >
            <el-icon><DocumentAdd /></el-icon>
            <span>保存为新模板</span>
          </el-button>
          <el-button
            type="primary"
            plain
            :disabled="!isExistingTemplate || Boolean(templateBusy)"
            :loading="templateBusy === 'updating'"
            data-testid="template-update"
            @click="updateCurrentTemplate"
          >
            <el-icon><Check /></el-icon>
            <span>更新当前模板</span>
          </el-button>
          <el-button
            type="danger"
            link
            :disabled="!isExistingTemplate || Boolean(templateBusy)"
            :loading="templateBusy === 'deleting'"
            data-testid="template-delete"
            @click="deleteCurrentTemplate"
          >
            <el-icon><Delete /></el-icon>
            <span>删除</span>
          </el-button>
        </div>
      </div>
      <div class="pr-tpl-status">
        <el-tag :type="templateStatus.type" effect="light" round data-testid="template-status">
          {{ templateStatus.text }}
        </el-tag>
        <span v-if="activeTemplate" class="pr-tpl-status__meta">
          创建 {{ formatTemplateTime(activeTemplate.createdAt) }} · 最近保存
          {{ formatTemplateTime(activeTemplate.updatedAt) }} · 第{{ activeTemplate.revision }}版
        </span>
        <span v-else class="pr-tpl-status__meta">
          新产品：填产品名后点「保存为新模板」；旧产品：选旧模板，改完点「更新当前模板」。
        </span>
      </div>
      <div
        v-if="cloudApiEnabled && cloudError"
        class="pr-tpl-error"
        data-testid="template-cloud-error"
      >
        <el-icon><WarningFilled /></el-icon>
        <span>
          {{ cloudError }} 当前显示本机最近一次缓存；新增、更新、删除需云端连接恢复后再操作。
        </span>
      </div>
      <div class="pr-tpl-note">
        <el-icon><InfoFilled /></el-icon>
        <span v-if="cloudApiEnabled">
          模板保存在云端共享存储，多人、多设备看到同一份数据；本机保留最近一次同步缓存供离线查看，云端离线时不能保存修改。
        </span>
        <span v-else>
          本地模式（未配置云端环境变量）：模板仅保存在当前浏览器本地，换设备或清除浏览器数据不会保留。
        </span>
      </div>
    </el-card>

    <!-- 假设提醒：参考工作簿已明确标注的两条未确认口径 -->
    <div class="pr-assumption">
      <el-icon class="pr-assumption__icon"><WarningFilled /></el-icon>
      <div>
        <div class="pr-assumption__title">估算口径提醒（结果不是平台承诺价）</div>
        <div class="pr-assumption__text">
          <b>方案A</b>
          沿用「前端价 ÷ 申报价」固定线性系数；参考记录中
          20.16→19.06（系数0.9454）、18.40→16.02（系数0.8707），系数并非常量，A 只作名义参考。
          <b>方案B</b>
          的「回报率→SHEIN供货价」按参考公式计算；「供货价→前端价」仍沿用「原前端价×新供货价÷原供货价」的
          <b>同比例假设</b>
          ，该业务公式尚未确认，实际以平台回读为准。
        </div>
      </div>
    </div>

    <!-- 参数输入 -->
    <el-card shadow="never" class="pr-card pr-input-card">
      <template #header>
        <div class="pr-card__head">
          <div class="pr-card__heading">
            <span class="pr-card__bar pr-card__bar--input"></span>
            <span>输入参数</span>
          </div>
          <span class="pr-card__hint">
            <el-icon><Lightning /></el-icon>
            实时计算 · 金额单位 USD / RMB，回报率填百分数（如 40 表示 40%）
          </span>
        </div>
      </template>

      <div class="pr-group-title">件均对标（本品件数 vs 竞品件数）</div>
      <div class="pr-form-grid pr-form-grid--four">
        <div
          v-for="f in benchmarkFields"
          :key="f.key"
          class="pr-field"
          :class="{ 'is-invalid': errorFields.has(f.key) }"
        >
          <label class="pr-field__label" :for="`pr-${f.key}`">{{ f.label }}</label>
          <el-input
            :id="`pr-${f.key}`"
            v-model="form[f.key]"
            :placeholder="f.placeholder || '请输入'"
            :data-field="f.key"
            inputmode="decimal"
            clearable
          >
            <template #suffix>
              <span class="pr-unit">{{ f.unit }}</span>
            </template>
          </el-input>
          <div v-if="f.hint" class="pr-field__hint">{{ f.hint }}</div>
        </div>
        <div class="pr-computed" data-testid="computed-target-front">
          <div class="pr-computed__label">
            <span>目标前端价</span>
            <el-tag type="primary" size="small" effect="plain" round>自动·件均折算</el-tag>
          </div>
          <strong class="pr-computed__value">{{ money(targetFront) }}</strong>
          <div class="pr-computed__formula">
            <template
              v-if="
                Number(form.benchmarkQuantity) > 0 &&
                Number(form.benchmarkFrontPrice) > 0 &&
                Number(form.quantity) > 0
              "
            >
              {{ money(Number(form.benchmarkFrontPrice)) }} ÷ {{ Number(form.benchmarkQuantity) }}件
              × {{ Number(form.quantity) }}件
            </template>
            <template v-else>对标前端价 ÷ 对标件数 × 本品件数</template>
          </div>
        </div>
      </div>

      <div class="pr-group-title pr-group-title--second">价格与回报率</div>
      <div class="pr-form-grid pr-form-grid--four">
        <div
          v-for="f in priceFields"
          :key="f.key"
          class="pr-field"
          :class="{ 'is-invalid': errorFields.has(f.key) }"
        >
          <label class="pr-field__label" :for="`pr-${f.key}`">{{ f.label }}</label>
          <el-input
            :id="`pr-${f.key}`"
            v-model="form[f.key]"
            :placeholder="f.placeholder || '请输入'"
            :data-field="f.key"
            inputmode="decimal"
            clearable
          >
            <template #suffix>
              <span class="pr-unit">{{ f.unit }}</span>
            </template>
          </el-input>
          <div v-if="f.hint" class="pr-field__hint">{{ f.hint }}</div>
        </div>
      </div>

      <div class="pr-group-title pr-group-title--second">SHEIN 活动参数</div>
      <div class="pr-form-grid pr-form-grid--five">
        <div
          v-for="f in activityFields"
          :key="f.key"
          class="pr-field"
          :class="{ 'is-invalid': errorFields.has(f.key), 'is-wide': f.wide }"
        >
          <label class="pr-field__label" :for="`pr-${f.key}`">{{ f.label }}</label>
          <el-input
            :id="`pr-${f.key}`"
            v-model="form[f.key]"
            :placeholder="f.placeholder || '请输入'"
            :data-field="f.key"
            inputmode="decimal"
            clearable
          >
            <template #suffix>
              <span class="pr-unit">{{ f.unit }}</span>
            </template>
          </el-input>
          <div v-if="f.hint" class="pr-field__hint">{{ f.hint }}</div>
        </div>
      </div>
    </el-card>

    <!-- 输入校验 -->
    <div v-if="issues.length" class="pr-issues" aria-live="polite">
      <div class="pr-issues__title">
        <el-icon><CircleCloseFilled /></el-icon>
        输入校验：{{ errorCount ? `${errorCount} 项需处理` : "有口径提醒" }}
      </div>
      <div
        v-for="(issue, idx) in issues"
        :key="`${issue.code}-${idx}`"
        class="pr-issue"
        :class="issue.level === 'error' ? 'pr-issue--error' : 'pr-issue--warning'"
      >
        <el-tag :type="issue.level === 'error' ? 'danger' : 'warning'" size="small" effect="plain">
          {{ issue.level === "error" ? "错误" : "提醒" }}
        </el-tag>
        <span>{{ issue.message }}</span>
      </div>
    </div>
    <el-alert
      v-else
      type="success"
      :closable="false"
      show-icon
      class="pr-success"
      :title="`校验通过：${result?.summary ?? '参数有效'}`"
    />

    <!-- 校验未通过 / 无法计算 -->
    <el-card v-if="!result || !a || !b || !d" shadow="never" class="pr-card pr-empty-card">
      <el-empty
        :image-size="92"
        :description="
          errorCount
            ? '参数校验未通过，暂时无法计算。请按上方红色提示补齐或修正输入。'
            : '暂无计算结果'
        "
      />
    </el-card>

    <template v-else>
      <!-- 基线 -->
      <div class="pr-baseline">
        <div class="pr-baseline__label">原值基线</div>
        <div class="pr-baseline__items">
          <div>
            <span>原申报价</span>
            <b>{{ money(result.original.declaredPrice) }}</b>
          </div>
          <div>
            <span>原前端价</span>
            <b>{{ money(result.original.frontPrice) }}</b>
          </div>
          <div>
            <span>竞品件均</span>
            <b>{{ money(result.benchmarkPerPiecePrice) }}/件</b>
          </div>
          <div>
            <span>原回报率</span>
            <b>{{ roiPct(result.original.roiPercent) }}</b>
          </div>
          <div>
            <span>原 SHEIN 供货价</span>
            <b>{{ money(result.original.sheinSupplyPrice) }}</b>
          </div>
          <div>
            <span>目标前端价</span>
            <b>{{ money(targetFront) }}</b>
          </div>
          <div>
            <span>目标回报率</span>
            <b>{{ roiPct(targetRoiPercent) }}</b>
          </div>
        </div>
      </div>

      <!-- 两种策略并列展示 -->
      <el-row :gutter="16" class="pr-strategies">
        <el-col :xs="24" :lg="12">
          <el-card shadow="never" class="pr-card pr-strategy pr-strategy--a">
            <div class="pr-strategy__top">
              <div class="pr-strategy__name">
                <span class="pr-pill pr-pill--a">方案 A</span>
                <h3>降低申报价</h3>
              </div>
              <el-tag :type="a.meetsTargetFront ? 'success' : 'danger'" effect="light" round>
                {{ a.meetsTargetFront ? "目标前端价达标" : "未达目标前端价" }}
              </el-tag>
            </div>
            <p class="pr-strategy__desc">降低申报价来降前端价；原回报率与 SHEIN 供货价保持不变。</p>
            <div class="pr-hero">
              <div class="pr-hero__item">
                <span class="pr-hero__label">建议申报价</span>
                <strong class="pr-hero__value pr-hero__value--a">
                  {{ money(a.finalDeclaredPrice) }}
                </strong>
                <small>
                  原 {{ money(original.declaredPrice) }} · 下调 {{ money(a.declaredPriceDrop) }}
                </small>
              </div>
              <div class="pr-hero__divider"></div>
              <div class="pr-hero__item">
                <span class="pr-hero__label">最终前端价（预计）</span>
                <strong class="pr-hero__value pr-hero__value--a">
                  {{ money(a.finalFrontPrice) }}
                </strong>
                <small>{{ targetGapText(a.finalFrontPrice) }}</small>
              </div>
            </div>
            <div class="pr-pairs">
              <div>
                <span>原 SHEIN 供货价</span>
                <b>{{ money(a.originalSheinSupplyPrice) }}</b>
              </div>
              <div class="pr-pair-arrow">→</div>
              <div>
                <span>新 SHEIN 供货价</span>
                <b>{{ money(a.newSheinSupplyPrice) }}</b>
              </div>
            </div>
            <div class="pr-kv-grid">
              <div>
                <span>回报率</span>
                <b>{{ roiPct(a.originalRoiPercent) }} → {{ roiPct(a.targetRoiPercent) }}（不变）</b>
              </div>
              <div>
                <span>申报价降额</span>
                <b>{{ money(a.declaredPriceDrop) }}</b>
              </div>
              <div>
                <span>申报价降幅</span>
                <b>{{ percent(a.declaredPriceDropRate) }}</b>
              </div>
              <div>
                <span>SHEIN 供货价降额</span>
                <b>{{ money(a.supplyPriceDrop) }}</b>
              </div>
              <div>
                <span>SHEIN 供货价降幅</span>
                <b>{{ percent(a.supplyPriceDropRate) }}</b>
              </div>
              <div>
                <span>SHEIN 到手（利润口径）</span>
                <b>{{ rmb(a.sheinTakeHomeRmb) }}</b>
              </div>
            </div>
            <div
              class="pr-room-box"
              :class="{ 'is-blocked': result.supplyRoomA.gap <= 0 }"
              data-testid="room-strategy-a"
            >
              <div class="pr-room-box__head">
                <div class="pr-room-box__title">
                  <el-icon><TrendCharts /></el-icon>
                  <span>降到建议申报价后，距 SHEIN 活动供货价还能降</span>
                </div>
                <el-tag
                  :type="result.supplyRoomA.gap > 0 ? 'success' : 'danger'"
                  size="small"
                  effect="plain"
                  round
                >
                  {{ result.supplyRoomA.gap > 0 ? "还有下调空间" : "已无下调空间" }}
                </el-tag>
              </div>
              <div class="pr-room-box__numbers">
                <div>
                  <span>还能降额</span>
                  <strong>{{ money(Math.max(0, result.supplyRoomA.gap)) }}</strong>
                </div>
                <div>
                  <span>还能降幅（相对建议申报价）</span>
                  <strong>{{ percent(Math.max(0, result.supplyRoomA.gapRate)) }}</strong>
                </div>
              </div>
              <div class="pr-room-box__formula">
                <template v-if="result.supplyRoomA.gap > 0">
                  还能降额 = 建议申报价 {{ money(a.finalDeclaredPrice) }} − SHEIN 活动供货价
                  {{ money(a.newSheinSupplyPrice) }}；还能降幅 = 还能降额 ÷ 建议申报价
                  {{ money(a.finalDeclaredPrice) }}
                </template>
                <template v-else>
                  SHEIN 活动供货价 {{ money(a.newSheinSupplyPrice) }} 已不低于建议申报价
                  {{ money(a.finalDeclaredPrice) }}，已无继续下调申报价的空间。
                </template>
              </div>
            </div>
            <div class="pr-formula-box pr-formula-box--a" data-testid="formula-strategy-a">
              <div class="pr-formula-box__title">
                <el-icon><Tickets /></el-icon>
                <span>降申报价公式</span>
              </div>
              <code>目标前端价 = 对标前端价 ÷ 对标件数 × 本品件数</code>
              <code>建议申报价 = ROUNDDOWN(原申报价 × 目标前端价 ÷ 原前端价, 2)</code>
              <code>预计最终前端价 = 建议申报价 × 原前端价 ÷ 原申报价</code>
              <code>申报价降额 = 原申报价 − 建议申报价；申报价降幅 = 降额 ÷ 原申报价</code>
            </div>
          </el-card>
        </el-col>

        <el-col :xs="24" :lg="12">
          <el-card shadow="never" class="pr-card pr-strategy pr-strategy--b">
            <div class="pr-strategy__top">
              <div class="pr-strategy__name">
                <span class="pr-pill pr-pill--b">方案 B</span>
                <h3>保持申报价不变 · 降低回报率</h3>
              </div>
              <el-tag :type="b.meetsTargetFront ? 'success' : 'danger'" effect="light" round>
                {{ b.meetsTargetFront ? "目标前端价达标" : "未达目标前端价" }}
              </el-tag>
            </div>
            <div class="pr-lock-note">
              <el-icon><Lock /></el-icon>
              <span>
                本方案
                <strong>不调整申报价</strong>
                ，申报价锁定在原值
                <b>{{ money(b.finalDeclaredPrice) }}</b>
                ；只把 SHEIN 回报率从
                <b>{{ roiPct(originalRoiPercent) }}</b>
                降到
                <b>{{ roiPct(targetRoiPercent) }}</b>
                。
              </span>
            </div>
            <div class="pr-hero">
              <div class="pr-hero__item">
                <span class="pr-hero__label">新 SHEIN 供货价</span>
                <strong class="pr-hero__value pr-hero__value--b">
                  {{ money(b.newSheinSupplyPrice) }}
                </strong>
                <small>
                  原 {{ money(b.originalSheinSupplyPrice) }} · 下调 {{ money(b.supplyPriceDrop) }}
                </small>
              </div>
              <div class="pr-hero__divider"></div>
              <div class="pr-hero__item">
                <span class="pr-hero__label">最终前端价（预计）</span>
                <strong class="pr-hero__value pr-hero__value--b">
                  {{ money(b.finalFrontPrice) }}
                </strong>
                <small>{{ targetGapText(b.finalFrontPrice) }}</small>
              </div>
            </div>
            <div class="pr-pairs">
              <div>
                <span>回报率</span>
                <b>{{ roiPct(b.originalRoiPercent) }} → {{ roiPct(b.targetRoiPercent) }}</b>
              </div>
              <div class="pr-pair-arrow">→</div>
              <div>
                <span>SHEIN 供货价降幅</span>
                <b>{{ percent(b.supplyPriceDropRate) }}</b>
              </div>
            </div>
            <div class="pr-kv-grid">
              <div>
                <span>建议申报价</span>
                <b>{{ money(b.finalDeclaredPrice) }}（保持原值）</b>
              </div>
              <div>
                <span>申报价降额</span>
                <b>{{ money(b.declaredPriceDrop) }}</b>
              </div>
              <div>
                <span>申报价降幅</span>
                <b>{{ percent(b.declaredPriceDropRate) }}</b>
              </div>
              <div>
                <span>SHEIN 供货价降额</span>
                <b>{{ money(b.supplyPriceDrop) }}</b>
              </div>
              <div>
                <span>目标回报率</span>
                <b>{{ roiPct(b.targetRoiPercent) }}</b>
              </div>
              <div>
                <span>目标 SHEIN 到手（RMB）</span>
                <b>{{ rmb(b.sheinTakeHomeRmb) }}</b>
              </div>
            </div>
            <div class="pr-formula-box pr-formula-box--b" data-testid="formula-strategy-b">
              <div class="pr-formula-box__title">
                <el-icon><Tickets /></el-icon>
                <span>降低回报率公式</span>
              </div>
              <code>成本基数 = (单件成本K × 件数L + 头程P) ÷ 汇率H</code>
              <code>固定部分 = SHEIN固定成本Z − 固定扣减</code>
              <code>新 SHEIN 供货价 = 成本基数 × 目标回报率 + 固定部分</code>
              <code>最终前端价 = 原前端价 × 新 SHEIN 供货价 ÷ 原 SHEIN 供货价</code>
              <code>
                达到目标允许的最高回报率 = (原SHEIN供货价 × 目标前端价 ÷ 原前端价 − 固定部分) ÷
                成本基数
              </code>
            </div>
          </el-card>
        </el-col>
      </el-row>

      <!-- 全字段结果明细 -->
      <el-card shadow="never" class="pr-card pr-detail-card">
        <template #header>
          <div class="pr-card__head">
            <div class="pr-card__heading">
              <span class="pr-card__bar pr-card__bar--a"></span>
              <span>结果明细</span>
            </div>
            <span class="pr-card__hint">金额保留两位小数，比例保留两位小数</span>
          </div>
        </template>
        <div class="pr-detail-wrap">
          <table class="pr-detail">
            <thead>
              <tr>
                <th>字段</th>
                <th>原值</th>
                <th class="is-a">方案 A · 降低申报价</th>
                <th class="is-b">方案 B · 保持申报价、降低回报率</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>原申报价</td>
                <td>{{ money(original.declaredPrice) }}</td>
                <td class="is-a">{{ money(original.declaredPrice) }}</td>
                <td class="is-b">{{ money(original.declaredPrice) }}</td>
              </tr>
              <tr class="pr-detail__strong">
                <td>建议申报价</td>
                <td>—</td>
                <td class="is-a">{{ money(a.finalDeclaredPrice) }}</td>
                <td class="is-b">
                  {{ money(b.finalDeclaredPrice) }}
                  <span class="pr-keep">保持原值</span>
                </td>
              </tr>
              <tr>
                <td>原前端价</td>
                <td>{{ money(original.frontPrice) }}</td>
                <td class="is-a">{{ money(original.frontPrice) }}</td>
                <td class="is-b">{{ money(original.frontPrice) }}</td>
              </tr>
              <tr>
                <td>目标前端价</td>
                <td>{{ money(targetFront) }}</td>
                <td class="is-a">{{ money(targetFront) }}</td>
                <td class="is-b">{{ money(targetFront) }}</td>
              </tr>
              <tr>
                <td>原回报率</td>
                <td>{{ roiPct(original.roiPercent) }}</td>
                <td class="is-a">{{ roiPct(a.originalRoiPercent) }}</td>
                <td class="is-b">{{ roiPct(b.originalRoiPercent) }}</td>
              </tr>
              <tr>
                <td>目标回报率</td>
                <td>{{ roiPct(targetRoiPercent) }}</td>
                <td class="is-a">—（方案A不调整回报率）</td>
                <td class="is-b">{{ roiPct(b.targetRoiPercent) }}</td>
              </tr>
              <tr class="pr-detail__strong">
                <td>最终回报率</td>
                <td>{{ roiPct(original.roiPercent) }}</td>
                <td class="is-a">{{ roiPct(a.targetRoiPercent) }}（保持原值）</td>
                <td class="is-b">{{ roiPct(b.targetRoiPercent) }}（目标值）</td>
              </tr>
              <tr>
                <td>原 SHEIN 供货价</td>
                <td>{{ money(original.sheinSupplyPrice) }}</td>
                <td class="is-a">{{ money(a.newSheinSupplyPrice) }}</td>
                <td class="is-b">{{ money(b.newSheinSupplyPrice) }}</td>
              </tr>
              <tr class="pr-detail__strong">
                <td>新 SHEIN 供货价</td>
                <td>—</td>
                <td class="is-a">
                  {{ money(a.newSheinSupplyPrice) }}
                  <span class="pr-keep">不变</span>
                </td>
                <td class="is-b">{{ money(b.newSheinSupplyPrice) }}</td>
              </tr>
              <tr>
                <td>申报价降额</td>
                <td>—</td>
                <td class="is-a">{{ money(a.declaredPriceDrop) }}</td>
                <td class="is-b">{{ money(b.declaredPriceDrop) }}</td>
              </tr>
              <tr>
                <td>申报价降幅</td>
                <td>—</td>
                <td class="is-a">{{ percent(a.declaredPriceDropRate) }}</td>
                <td class="is-b">{{ percent(b.declaredPriceDropRate) }}</td>
              </tr>
              <tr>
                <td>SHEIN 供货价降额</td>
                <td>—</td>
                <td class="is-a">{{ money(a.supplyPriceDrop) }}</td>
                <td class="is-b">{{ money(b.supplyPriceDrop) }}</td>
              </tr>
              <tr>
                <td>SHEIN 供货价降幅</td>
                <td>—</td>
                <td class="is-a">{{ percent(a.supplyPriceDropRate) }}</td>
                <td class="is-b">{{ percent(b.supplyPriceDropRate) }}</td>
              </tr>
              <tr class="pr-detail__strong">
                <td>距 SHEIN 活动供货价还能降额（方案A）</td>
                <td>—</td>
                <td class="is-a">{{ money(Math.max(0, result.supplyRoomA.gap)) }}</td>
                <td class="is-b">—</td>
              </tr>
              <tr class="pr-detail__strong">
                <td>还能降幅（相对建议申报价，方案A）</td>
                <td>—</td>
                <td class="is-a">
                  {{ percent(Math.max(0, result.supplyRoomA.gapRate)) }}
                </td>
                <td class="is-b">—</td>
              </tr>
              <tr>
                <td>原申报价 → SHEIN 活动供货价总降额（方案A）</td>
                <td>—</td>
                <td class="is-a">{{ money(Math.max(0, result.supplyRoomA.totalDrop)) }}</td>
                <td class="is-b">—</td>
              </tr>
              <tr>
                <td>原申报价 → SHEIN 活动供货价总降幅（方案A）</td>
                <td>—</td>
                <td class="is-a">
                  {{ percent(Math.max(0, result.supplyRoomA.totalDropRate)) }}
                </td>
                <td class="is-b">—</td>
              </tr>
              <tr class="pr-detail__final">
                <td>最终前端价（预计）</td>
                <td>—</td>
                <td class="is-a">{{ money(a.finalFrontPrice) }}</td>
                <td class="is-b">{{ money(b.finalFrontPrice) }}</td>
              </tr>
              <tr>
                <td>最终前端价较原前端价降幅</td>
                <td>—</td>
                <td class="is-a">{{ percent(a.frontPriceDropRate) }}</td>
                <td class="is-b">{{ percent(b.frontPriceDropRate) }}</td>
              </tr>
              <tr>
                <td>目标前端价判定</td>
                <td>—</td>
                <td class="is-a">
                  <el-tag
                    :type="a.meetsTargetFront ? 'success' : 'danger'"
                    size="small"
                    effect="light"
                  >
                    {{ a.meetsTargetFront ? "达标" : "未达标" }}
                  </el-tag>
                </td>
                <td class="is-b">
                  <el-tag
                    :type="b.meetsTargetFront ? 'success' : 'danger'"
                    size="small"
                    effect="light"
                  >
                    {{ b.meetsTargetFront ? "达标" : "未达标" }}
                  </el-tag>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </el-card>

      <!-- 差异对比 -->
      <el-card shadow="never" class="pr-card pr-compare-card">
        <template #header>
          <div class="pr-card__head">
            <div class="pr-card__heading">
              <span class="pr-card__bar pr-card__bar--compare"></span>
              <span>两种策略的差异对比</span>
            </div>
            <span
              class="pr-summary-tag"
              :class="{ 'is-ok': result.targetFrontMet, 'is-bad': !result.targetFrontMet }"
            >
              {{ result.summary }}
            </span>
          </div>
        </template>

        <div class="pr-diff-cards">
          <div class="pr-diff-card">
            <span class="pr-diff-card__label">最终前端价差</span>
            <strong>{{ money(Math.abs(d.finalFrontAminusB)) }}</strong>
            <small>
              {{
                d.finalFrontAminusB >= 0
                  ? `方案B 比 A 低 ${percent(Math.abs(d.finalFrontDiffRateVsA))}`
                  : `方案A 比 B 低 ${percent(Math.abs(d.finalFrontDiffRateVsA))}`
              }}
            </small>
          </div>
          <div class="pr-diff-card pr-diff-card--a">
            <span class="pr-diff-card__label">申报价让利差</span>
            <strong>{{ money(Math.abs(d.declaredAminusB)) }}</strong>
            <small>
              方案A 比原申报价低 {{ percent(a.declaredPriceDropRate) }}；方案B 不降申报价
            </small>
          </div>
          <div class="pr-diff-card pr-diff-card--b">
            <span class="pr-diff-card__label">SHEIN 供货价差</span>
            <strong>{{ money(Math.abs(d.supplyAminusB)) }}</strong>
            <small>方案B 比 A 低 {{ percent(Math.abs(d.supplyDiffRateVsA)) }}</small>
          </div>
          <div class="pr-diff-card">
            <span class="pr-diff-card__label">回报率差</span>
            <strong>{{ Math.abs(d.roiAPercentMinusBPercentPoints).toFixed(2) }} pp</strong>
            <small>
              方案A 比方案B 高 {{ Math.abs(d.roiAPercentMinusBPercentPoints).toFixed(2) }} 个百分点
            </small>
          </div>
        </div>

        <el-table :data="comparisonRows" border size="small" class="pr-compare-table">
          <el-table-column prop="dimension" label="对比项" min-width="160" />
          <el-table-column prop="a" label="方案A · 降低申报价" min-width="180" />
          <el-table-column prop="b" label="方案B · 保持申报价、降低回报率" min-width="220" />
          <el-table-column prop="diff" label="差异 / 经营含义" min-width="250" />
        </el-table>

        <div class="pr-insight">
          <el-icon><Opportunity /></el-icon>
          <span>
            <b>怎么选：</b>
            方案A 不动回报率和 SHEIN 供货价，但申报价从{{ money(original.declaredPrice) }}降到{{
              money(a.finalDeclaredPrice)
            }}，回报率仍为{{ roiPct(a.targetRoiPercent) }}；方案B
            不动申报价，保住标价盘，但回报率降到{{ roiPct(b.targetRoiPercent) }}，SHEIN 到手由{{
              rmb(a.sheinTakeHomeRmb)
            }}变成{{ rmb(b.sheinTakeHomeRmb) }}，少赚{{
              rmb(a.sheinTakeHomeRmb - b.sheinTakeHomeRmb)
            }}。
          </span>
        </div>

        <div class="pr-aux">
          <span>
            成本基数
            <b>{{ money(result.costBaseUsd) }}</b>
          </span>
          <span>
            固定部分
            <b>{{ money(result.fixedPartUsd) }}</b>
          </span>
          <span>
            达到目标所需 SHEIN 供货价
            <b>{{ money(result.requiredSupplyPrice) }}</b>
          </span>
          <span>
            达到目标允许的最高回报率
            <b>{{ percent(result.requiredRoi) }}</b>
            <el-tag
              :type="result.requiredRoiFeasible === '可行' ? 'success' : 'danger'"
              size="small"
              effect="plain"
            >
              {{ result.requiredRoiFeasible }}
            </el-tag>
          </span>
          <span>
            原 SHEIN 到手
            <b>{{ rmb(original.sheinTakeHomeRmb) }}</b>
          </span>
          <span>
            目标 SHEIN 到手
            <b>{{ rmb(result.targetTakeHomeRmb) }}</b>
          </span>
        </div>
      </el-card>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import {
  calculate,
  REFERENCE_INPUT,
  type CalculatorInput,
  type NumericInputKey,
} from "./calculator";
import {
  createTemplate,
  deleteTemplate,
  normalizeTemplateValues,
  parseTemplates,
  TEMPLATE_NAME_MAX_LENGTH,
  TEMPLATE_STORAGE_KEY,
  updateTemplate,
  type SavedTemplate,
} from "./templates";
import {
  createCloudTemplate,
  deleteCloudTemplate,
  getTemplateApiConfig,
  listCloudTemplates,
  updateCloudTemplate,
} from "./templateApi";

defineOptions({ name: "SheinPriceCalculator" });

interface FieldConfig {
  key: NumericInputKey;
  label: string;
  unit: string;
  placeholder?: string;
  hint?: string;
  wide?: boolean;
}

const benchmarkFields: FieldConfig[] = [
  { key: "quantity", label: "本品件数 L", unit: "件", hint: "同时用于活动成本基数" },
  { key: "benchmarkQuantity", label: "对标件数（竞品）", unit: "件" },
  { key: "benchmarkFrontPrice", label: "对标前端价（竞品）", unit: "USD" },
];

const priceFields: FieldConfig[] = [
  { key: "originalDeclaredPrice", label: "原申报价", unit: "USD" },
  { key: "originalFrontPrice", label: "原前端价", unit: "USD" },
  { key: "originalRoiPercent", label: "原回报率", unit: "%" },
  { key: "targetRoiPercent", label: "目标回报率", unit: "%", hint: "方案B降回报率的目标" },
];

const activityFields: FieldConfig[] = [
  { key: "unitCostRmb", label: "单件成本 K", unit: "RMB" },
  { key: "firstLegCostRmb", label: "头程费用 P", unit: "RMB" },
  { key: "exchangeRate", label: "汇率 H", unit: "RMB/USD" },
  { key: "sheinFixedCostUsd", label: "SHEIN 固定成本 Z", unit: "USD" },
  {
    key: "fixedDeductionUsd",
    label: "固定扣减",
    unit: "USD",
    hint: "可填0或2.99；低价单有运费补贴时填0",
  },
];

type FormState = Record<NumericInputKey, string>;
const FORM_KEYS = Object.keys(REFERENCE_INPUT) as NumericInputKey[];

function toForm(input: CalculatorInput): FormState {
  const out = {} as FormState;
  for (const key of Object.keys(input) as NumericInputKey[]) {
    const value = input[key];
    out[key] = value === null || value === undefined || Number.isNaN(value) ? "" : String(value);
  }
  return out;
}

const form = reactive<FormState>(toForm(REFERENCE_INPUT));

function loadReference() {
  Object.assign(form, toForm(REFERENCE_INPUT));
}

function clearForm() {
  for (const key of Object.keys(form) as NumericInputKey[]) {
    form[key] = "";
  }
}

// ---------------------------------------------------------------------------
// 产品模板：云端（Cloudflare Worker + KV）为唯一共享源，本机 localStorage 仅作缓存；
// 未配置云端环境变量时退化为纯本地模式。
// 新产品自定义名称另存，旧模板载入后更新（带 revision 冲突检测）。
// ---------------------------------------------------------------------------
const templateApiConfig = getTemplateApiConfig(
  import.meta.env as unknown as Record<string, unknown>
);
const cloudApiEnabled = Boolean(templateApiConfig);
const TEMPLATE_MIGRATED_KEY = "shein-price-calculator:templates:cloud-migrated:v1";

function readStoredTemplates(): SavedTemplate[] {
  try {
    return parseTemplates(window.localStorage.getItem(TEMPLATE_STORAGE_KEY));
  } catch {
    return [];
  }
}

const templates = ref<SavedTemplate[]>(readStoredTemplates());
const activeTemplateId = ref("");
const selectedTemplateId = ref("");
const productName = ref("");
const cloudState = ref<"local" | "syncing" | "online" | "offline">(
  templateApiConfig ? "syncing" : "local"
);
const cloudError = ref("");
const cloudSyncedAt = ref("");
const templateBusy = ref<"" | "refresh" | "saving" | "updating" | "deleting">("");

function currentTemplateValues(): Record<string, string> {
  const out: Record<string, string> = {};
  for (const key of FORM_KEYS) out[key] = typeof form[key] === "string" ? form[key] : "";
  return out;
}

/** 只按计算器认识的字段顺序生成快照，用于判断旧模板是否有未保存修改。 */
function canonicalTemplateValues(values: Record<string, string>): string {
  const normalized = normalizeTemplateValues(values);
  const ordered: Record<string, string> = {};
  for (const key of FORM_KEYS) ordered[key] = normalized[key] ?? "";
  return JSON.stringify(ordered);
}

const activeTemplate = computed(
  () => templates.value.find((item) => item.id === activeTemplateId.value) ?? null
);
const isExistingTemplate = computed(() => Boolean(activeTemplate.value));
const sortedTemplates = computed(() =>
  templates.value
    .slice()
    .sort(
      (a, b) => b.updatedAt.localeCompare(a.updatedAt) || a.name.localeCompare(b.name, "zh-Hans-CN")
    )
);
const isTemplateDirty = computed(() => {
  const active = activeTemplate.value;
  if (!active) return true;
  return (
    canonicalTemplateValues(currentTemplateValues()) !== canonicalTemplateValues(active.values)
  );
});
const templateStatus = computed<{
  type: "success" | "warning" | "info";
  text: string;
}>(() => {
  const active = activeTemplate.value;
  if (!active) return { type: "info", text: "新建模板（未保存）" };
  if (isTemplateDirty.value)
    return { type: "warning", text: `当前模板：${active.name} · 有未保存修改` };
  return { type: "success", text: `当前模板：${active.name} · 已保存` };
});
const templateCloudBadge = computed<{
  type: "success" | "warning" | "info" | "danger";
  text: string;
}>(() => {
  if (!cloudApiEnabled) return { type: "info", text: "本地模式（未配置云端）" };
  if (templateBusy.value === "refresh" || cloudState.value === "syncing") {
    return { type: "info", text: "云端同步中…" };
  }
  if (cloudState.value === "online") {
    return {
      type: "success",
      text: cloudSyncedAt.value ? `云端共享已连接 · ${cloudSyncedAt.value}` : "云端共享已连接",
    };
  }
  return { type: "danger", text: "云端离线 · 当前显示本机缓存" };
});

function formatTemplateTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function makeTemplateId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `tpl-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function commitTemplates(next: SavedTemplate[]): boolean {
  try {
    window.localStorage.setItem(TEMPLATE_STORAGE_KEY, JSON.stringify(next));
    templates.value = next;
    return true;
  } catch {
    ElMessage.error("保存失败：当前浏览器本地存储不可用或空间已满，模板未保存。");
    return false;
  }
}

function writeTemplateCache(next: SavedTemplate[]) {
  templates.value = next;
  try {
    window.localStorage.setItem(TEMPLATE_STORAGE_KEY, JSON.stringify(next));
  } catch {
    /* 云端已成功保存，本地缓存写失败只影响离线查看，不当作保存失败。 */
  }
}

async function refreshFromCloud(showSuccess = false) {
  if (!templateApiConfig) return;
  if (templateBusy.value && templateBusy.value !== "refresh") return;
  templateBusy.value = "refresh";
  cloudState.value = "syncing";
  cloudError.value = "";
  try {
    const res = await listCloudTemplates(templateApiConfig);
    if (!res.ok) {
      cloudState.value = "offline";
      cloudError.value = res.message;
      if (showSuccess) ElMessage.error(`刷新云端模板失败：${res.message}`);
      return;
    }
    // 刷新前先记住“当前模板是谁、本地是否已有未保存修改”，用于合并其他设备的更新。
    const activeBefore = activeTemplateId.value;
    const previousActive = activeTemplate.value;
    const dirtyBefore = isTemplateDirty.value;
    const cloudList = res.value.slice();
    let migratedCount = 0;
    let migrationError = "";
    let alreadyMigrated = false;
    try {
      alreadyMigrated = window.localStorage.getItem(TEMPLATE_MIGRATED_KEY) === "1";
    } catch {
      alreadyMigrated = false;
    }
    if (!alreadyMigrated) {
      // 旧版本地模板只迁移一次：云端已有同 id/同名则跳过，不覆盖云端版本。
      for (const legacy of readStoredTemplates()) {
        const sameName = cloudList.some(
          (item) => item.name.toLocaleLowerCase() === legacy.name.toLocaleLowerCase()
        );
        if (sameName || cloudList.some((item) => item.id === legacy.id)) continue;
        const created = await createCloudTemplate(templateApiConfig, legacy.name, legacy.values);
        if (created.ok) {
          cloudList.push(created.value);
          migratedCount++;
        } else if (created.code === "duplicate_name" || created.code === "duplicate_id") {
          continue;
        } else {
          migrationError = created.message;
          break;
        }
      }
      if (!migrationError) {
        try {
          window.localStorage.setItem(TEMPLATE_MIGRATED_KEY, "1");
        } catch {
          /* 忽略迁移标记写入失败；下次再比对同名幂等 */
        }
      }
    }
    if (migrationError) {
      cloudState.value = "offline";
      cloudError.value = `本机旧模板迁移云端失败：${migrationError}`;
      ElMessage.error(cloudError.value);
      return;
    }
    writeTemplateCache(cloudList);
    cloudState.value = "online";
    cloudSyncedAt.value = new Date().toLocaleTimeString("zh-CN", { hour12: false });
    if (activeBefore) {
      const fresh = cloudList.find((item) => item.id === activeBefore);
      if (!fresh) {
        activeTemplateId.value = "";
        selectedTemplateId.value = "";
        productName.value = "";
        if (showSuccess) ElMessage.warning("当前模板已被其他设备删除，已退出该模板。");
      } else if (!dirtyBefore) {
        // 本地没有未保存修改：自动采用云端最新版本（包括其他设备的更新）。
        applyTemplate(fresh);
      } else if (previousActive && fresh.revision !== previousActive.revision) {
        ElMessage.warning(
          `云端模板「${fresh.name}」已更新到第${fresh.revision}版；你本地有未保存修改，已保留当前输入。如需云端最新版请从下拉重新载入。`
        );
      }
    }
    if (migratedCount > 0) {
      ElMessage.success(`已将本机 ${migratedCount} 个旧模板同步到云端。`);
    } else if (showSuccess) {
      ElMessage.success("已刷新云端模板列表。");
    }
  } catch {
    cloudState.value = "offline";
    cloudError.value = "云端模板同步异常，请稍后重试。";
  } finally {
    templateBusy.value = "";
  }
}

onMounted(() => {
  if (templateApiConfig) void refreshFromCloud(false);
});

function applyTemplate(tpl: SavedTemplate) {
  const values = normalizeTemplateValues(tpl.values);
  for (const key of FORM_KEYS) form[key] = typeof values[key] === "string" ? values[key] : "";
  activeTemplateId.value = tpl.id;
  selectedTemplateId.value = tpl.id;
  productName.value = tpl.name;
}

async function handleTemplateSelect(id: string) {
  if (!id) return;
  const target = templates.value.find((item) => item.id === id);
  if (!target) return;
  if (id === activeTemplateId.value) return;
  if (isTemplateDirty.value) {
    try {
      await ElMessageBox.confirm(
        activeTemplate.value
          ? `当前模板「${activeTemplate.value.name}」有未保存修改，载入「${target.name}」会覆盖当前输入，确定继续吗？`
          : `当前是未保存的新模板输入，载入旧模板「${target.name}」会覆盖这些数值，确定继续吗？`,
        "切换产品模板",
        {
          confirmButtonText: "继续载入",
          cancelButtonText: "取消",
          type: "warning",
        }
      );
    } catch {
      selectedTemplateId.value = activeTemplateId.value || "";
      return;
    }
  }
  applyTemplate(target);
  ElMessage.success(`已载入模板「${target.name}」，修改参数后点“更新当前模板”保存。`);
}

function startNewTemplate() {
  if (templateBusy.value) return;
  activeTemplateId.value = "";
  selectedTemplateId.value = "";
  productName.value = "";
  ElMessage.info("已进入新建模板模式：当前参数已保留，按新产品修改后填名称并点“保存为新模板”。");
}

async function saveAsNewTemplate() {
  if (templateBusy.value) return;
  if (templateApiConfig) {
    const name = productName.value.trim();
    if (!name) {
      ElMessage.warning("请输入产品名称（模板名），不能为空。");
      return;
    }
    templateBusy.value = "saving";
    try {
      const res = await createCloudTemplate(templateApiConfig, name, currentTemplateValues());
      if (!res.ok) {
        if (res.status === 0) {
          cloudState.value = "offline";
          cloudError.value = res.message;
        }
        if (res.code === "duplicate_name") {
          templateBusy.value = "";
          await refreshFromCloud(false);
        }
        ElMessage.error(`保存失败：${res.message}`);
        return;
      }
      const created = res.value;
      writeTemplateCache([...templates.value, created]);
      activeTemplateId.value = created.id;
      selectedTemplateId.value = created.id;
      productName.value = created.name;
      cloudState.value = "online";
      cloudSyncedAt.value = new Date().toLocaleTimeString("zh-CN", { hour12: false });
      ElMessage.success(`已保存新产品模板「${created.name}」（第1版，已同步云端）。`);
    } finally {
      templateBusy.value = "";
    }
    return;
  }
  const result = createTemplate(templates.value, productName.value, currentTemplateValues(), {
    id: makeTemplateId(),
    now: new Date().toISOString(),
  });
  if (!result.ok) {
    ElMessage.warning(result.message);
    return;
  }
  if (!commitTemplates(result.templates)) return;
  activeTemplateId.value = result.template.id;
  selectedTemplateId.value = result.template.id;
  productName.value = result.template.name;
  ElMessage.success(`已保存新产品模板「${result.template.name}」（第1版）。`);
}

async function updateCurrentTemplate() {
  if (templateBusy.value) return;
  const active = activeTemplate.value;
  if (!active) {
    ElMessage.warning("当前没有选中的旧模板。新产品请先填产品名称，再点“保存为新模板”。");
    return;
  }
  if (templateApiConfig) {
    templateBusy.value = "updating";
    try {
      const res = await updateCloudTemplate(
        templateApiConfig,
        active.id,
        currentTemplateValues(),
        active.revision
      );
      if (!res.ok) {
        if (res.status === 0) {
          cloudState.value = "offline";
          cloudError.value = res.message;
        }
        if (res.code === "revision_conflict" || res.code === "not_found") {
          templateBusy.value = "";
          await refreshFromCloud(false);
        }
        ElMessage.error(`更新失败：${res.message}`);
        return;
      }
      const updated = res.value;
      writeTemplateCache(templates.value.map((item) => (item.id === updated.id ? updated : item)));
      productName.value = updated.name;
      cloudState.value = "online";
      cloudSyncedAt.value = new Date().toLocaleTimeString("zh-CN", { hour12: false });
      ElMessage.success(`已更新模板「${updated.name}」到第${updated.revision}版（云端已同步）。`);
    } finally {
      templateBusy.value = "";
    }
    return;
  }
  const result = updateTemplate(
    templates.value,
    active.id,
    currentTemplateValues(),
    new Date().toISOString()
  );
  if (!result.ok) {
    ElMessage.warning(result.message);
    return;
  }
  if (!commitTemplates(result.templates)) return;
  productName.value = result.template.name;
  ElMessage.success(`已更新模板「${result.template.name}」到第${result.template.revision}版。`);
}

async function deleteCurrentTemplate() {
  if (templateBusy.value) return;
  const active = activeTemplate.value;
  if (!active) return;
  try {
    await ElMessageBox.confirm(
      templateApiConfig
        ? `确定删除云端产品模板「${active.name}」吗？删除后其他设备也将看不到该模板，当前页面数值会保留。`
        : `确定删除产品模板「${active.name}」吗？只删除本地保存的模板，当前页面数值会保留。`,
      "删除产品模板",
      {
        confirmButtonText: "删除",
        cancelButtonText: "取消",
        type: "warning",
      }
    );
  } catch {
    return;
  }
  if (templateApiConfig) {
    templateBusy.value = "deleting";
    try {
      const res = await deleteCloudTemplate(templateApiConfig, active.id);
      if (!res.ok) {
        if (res.status === 0) {
          cloudState.value = "offline";
          cloudError.value = res.message;
        }
        ElMessage.error(`删除失败：${res.message}`);
        return;
      }
      writeTemplateCache(templates.value.filter((item) => item.id !== active.id));
      activeTemplateId.value = "";
      selectedTemplateId.value = "";
      productName.value = "";
      cloudState.value = "online";
      ElMessage.success(`已删除云端模板「${active.name}」。`);
    } finally {
      templateBusy.value = "";
    }
    return;
  }
  if (!commitTemplates(deleteTemplate(templates.value, active.id))) return;
  activeTemplateId.value = "";
  selectedTemplateId.value = "";
  productName.value = "";
  ElMessage.success(`已删除模板「${active.name}」。`);
}

function toCalcInput(): CalculatorInput {
  const out = {} as CalculatorInput;
  for (const key of Object.keys(form) as NumericInputKey[]) {
    const raw = form[key].trim();
    // 空 = null；非数字输入保留为 NaN，由引擎给出“必须是有效数字”的明确提示。
    out[key] = raw === "" ? null : Number(raw);
  }
  return out;
}

const outcome = computed(() => calculate(toCalcInput()));
const result = computed(() => outcome.value.result);
const issues = computed(() => outcome.value.issues);
const errorCount = computed(() => issues.value.filter((i) => i.level === "error").length);
const errorFields = computed(
  () =>
    new Set(
      issues.value.filter((i) => i.level === "error" && i.field).map((i) => i.field as string)
    )
);

const a = computed(() => result.value?.strategyA ?? null);
const b = computed(() => result.value?.strategyB ?? null);
const d = computed(() => result.value?.difference ?? null);
const EMPTY_ORIGINAL = {
  declaredPrice: Number.NaN,
  frontPrice: Number.NaN,
  roiPercent: Number.NaN,
  sheinSupplyPrice: Number.NaN,
  sheinTakeHomeRmb: Number.NaN,
};
const original = computed(() => result.value?.original ?? EMPTY_ORIGINAL);

const targetFront = computed(() => {
  const manual = toCalcInput().targetFrontPrice;
  if (typeof manual === "number" && Number.isFinite(manual)) return manual;
  const own = Number(form.quantity);
  const benchCount = Number(form.benchmarkQuantity);
  const benchFront = Number(form.benchmarkFrontPrice);
  if (
    Number.isFinite(own) &&
    own > 0 &&
    Number.isFinite(benchCount) &&
    benchCount > 0 &&
    Number.isFinite(benchFront) &&
    benchFront > 0
  ) {
    return (benchFront / benchCount) * own;
  }
  return Number.NaN;
});
const originalRoiPercent = computed(() => {
  const n = toCalcInput().originalRoiPercent;
  return typeof n === "number" && Number.isFinite(n) ? n : NaN;
});
const targetRoiPercent = computed(() => {
  const n = toCalcInput().targetRoiPercent;
  return typeof n === "number" && Number.isFinite(n) ? n : NaN;
});
/** 金额统一两位小数（USD）。 */
function money(value: number): string {
  return Number.isFinite(value) ? `$${value.toFixed(2)}` : "—";
}

/** 金额统一两位小数（RMB）。 */
function rmb(value: number): string {
  return Number.isFinite(value) ? `¥${value.toFixed(2)}` : "—";
}

/** 小数比例 → 两位小数百分比。 */
function percent(value: number): string {
  return Number.isFinite(value) ? `${(value * 100).toFixed(2)}%` : "—";
}

/** 已经是百分数值的回报率 → 两位小数百分比。 */
function roiPct(value: number): string {
  return Number.isFinite(value) ? `${value.toFixed(2)}%` : "—";
}

function targetGapText(front: number): string {
  const target = targetFront.value;
  if (!Number.isFinite(front) || !Number.isFinite(target)) return "";
  const gap = target - front;
  if (gap >= -1e-9) return `目标 ${money(target)} · 低于目标 ${money(Math.max(0, gap))}`;
  return `目标 ${money(target)} · 高于目标 ${money(-gap)}`;
}

const comparisonRows = computed(() => {
  const r = result.value;
  if (!r) return [];
  const sa = r.strategyA;
  const sb = r.strategyB;
  const diff = r.difference;
  const gapA = targetFront.value - sa.finalFrontPrice;
  const gapB = targetFront.value - sb.finalFrontPrice;
  const roiDiff = diff.roiAPercentMinusBPercentPoints;
  const takeHomeDiff = sa.sheinTakeHomeRmb - sb.sheinTakeHomeRmb;
  return [
    {
      dimension: "建议申报价",
      a: money(sa.finalDeclaredPrice),
      b: `${money(sb.finalDeclaredPrice)}（保持原值）`,
      diff: `方案A 比 B 低 ${money(Math.abs(diff.declaredAminusB))}（${percent(sa.declaredPriceDropRate)}）`,
    },
    {
      dimension: "新 SHEIN 供货价",
      a: `${money(sa.newSheinSupplyPrice)}（不变）`,
      b: money(sb.newSheinSupplyPrice),
      diff: `方案B 比 A 低 ${money(Math.abs(diff.supplyAminusB))}（${percent(Math.abs(diff.supplyDiffRateVsA))}）`,
    },
    {
      dimension: "最终回报率",
      a: `${roiPct(sa.targetRoiPercent)}（保持原值）`,
      b: roiPct(sb.targetRoiPercent),
      diff:
        roiDiff >= 0
          ? `方案A 比 B 高 ${Math.abs(roiDiff).toFixed(2)} 个百分点`
          : `方案B 比 A 高 ${Math.abs(roiDiff).toFixed(2)} 个百分点`,
    },
    {
      dimension: "最终前端价（预计）",
      a: money(sa.finalFrontPrice),
      b: money(sb.finalFrontPrice),
      diff:
        diff.finalFrontAminusB >= 0
          ? `方案B 比 A 低 ${money(Math.abs(diff.finalFrontAminusB))}（${percent(Math.abs(diff.finalFrontDiffRateVsA))}）`
          : `方案A 比 B 低 ${money(Math.abs(diff.finalFrontAminusB))}（${percent(Math.abs(diff.finalFrontDiffRateVsA))}）`,
    },
    {
      dimension: "SHEIN 到手（RMB）",
      a: rmb(sa.sheinTakeHomeRmb),
      b: rmb(sb.sheinTakeHomeRmb),
      diff:
        takeHomeDiff >= 0
          ? `方案A 比 B 高 ${rmb(Math.abs(takeHomeDiff))}`
          : `方案B 比 A 高 ${rmb(Math.abs(takeHomeDiff))}`,
    },
    {
      dimension: "目标前端价核对",
      a: sa.meetsTargetFront
        ? `达标，低于目标 ${money(Math.max(0, gapA))}`
        : `未达标，高于目标 ${money(-gapA)}`,
      b: sb.meetsTargetFront
        ? `达标，低于目标 ${money(Math.max(0, gapB))}`
        : `未达标，高于目标 ${money(-gapB)}`,
      diff:
        sa.meetsTargetFront && sb.meetsTargetFront
          ? "两条路径均达到目标，可按经营偏好二选一"
          : r.summary,
    },
  ];
});
</script>

<style scoped lang="scss">
.pr-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 14px 16px 28px;
  font-variant-numeric: tabular-nums;
}

.pr-head {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: flex-start;
  justify-content: space-between;

  &__title {
    margin: 0 0 4px;
    font-size: 20px;
    font-weight: 600;
    color: var(--el-text-color-primary);
  }

  &__desc {
    max-width: 760px;
    margin: 0;
    font-size: 13px;
    line-height: 1.65;
    color: var(--el-text-color-secondary);
  }

  &__actions {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
  }
}

.pr-assumption {
  display: flex;
  gap: 10px;
  align-items: flex-start;
  padding: 11px 14px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--el-text-color-regular);
  background: var(--el-color-warning-light-9);
  border: 1px solid var(--el-color-warning-light-5);
  border-radius: 10px;

  &__icon {
    flex: 0 0 auto;
    margin-top: 2px;
    font-size: 17px;
    color: var(--el-color-warning);
  }

  &__title {
    margin-bottom: 2px;
    font-weight: 600;
    color: var(--el-color-warning);
  }

  &__text {
    color: var(--el-text-color-regular);

    b {
      color: var(--el-text-color-primary);
    }
  }
}

.pr-card {
  overflow: visible;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 12px;

  :deep(.el-card__header) {
    padding: 12px 16px;
    border-bottom-color: var(--el-border-color-lighter);
  }

  :deep(.el-card__body) {
    padding: 16px;
  }

  &__head {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
    justify-content: space-between;
  }

  &__heading {
    display: flex;
    gap: 8px;
    align-items: center;
    font-size: 15px;
    font-weight: 600;
    color: var(--el-text-color-primary);
  }

  &__bar {
    width: 4px;
    height: 15px;
    background: var(--el-color-primary);
    border-radius: 3px;

    &--a {
      background: var(--el-color-primary);
    }

    &--b {
      background: var(--el-color-warning);
    }

    &--compare {
      background: var(--el-color-success);
    }
  }

  &__hint {
    display: inline-flex;
    gap: 4px;
    align-items: center;
    font-size: 12px;
    color: var(--el-text-color-placeholder);
  }
}

.pr-input-card {
  :deep(.el-card__body) {
    padding-top: 12px;
  }
}

.pr-tpl-card {
  border-top: 3px solid var(--el-color-primary-light-3);

  :deep(.el-card__body) {
    padding-top: 12px;
    padding-bottom: 12px;
  }
}

.pr-tpl-headright {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 10px;
  align-items: center;
  justify-content: flex-end;

  :deep(.el-tag) {
    display: inline-flex;
    gap: 4px;
    align-items: center;
  }
}

.pr-tpl-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 14px;
  align-items: flex-end;
}

.pr-tpl-field {
  display: flex;
  flex: 1 1 240px;
  flex-direction: column;
  gap: 5px;
  min-width: 0;

  label {
    overflow: hidden;
    font-size: 12px;
    font-weight: 500;
    color: var(--el-text-color-regular);
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  :deep(.el-input__wrapper),
  :deep(.el-select__wrapper) {
    border-radius: 7px;
  }

  :deep(.el-input.is-disabled .el-input__inner) {
    color: var(--el-text-color-primary);
    -webkit-text-fill-color: var(--el-text-color-primary);
  }
}

.pr-tpl-select {
  width: 100%;
}

.pr-tpl-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-left: auto;
}

.pr-tpl-option {
  display: flex;
  gap: 18px;
  align-items: center;
  justify-content: space-between;

  small {
    font-size: 11px;
    color: var(--el-text-color-placeholder);
  }
}

.pr-tpl-status {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 12px;
  align-items: center;
  padding: 8px 12px;
  margin-top: 12px;
  background: var(--el-fill-color-lighter);
  border: 1px dashed var(--el-border-color-lighter);
  border-radius: 8px;

  &__meta {
    font-size: 11px;
    line-height: 1.6;
    color: var(--el-text-color-secondary);
  }
}

.pr-tpl-note {
  display: flex;
  gap: 5px;
  align-items: flex-start;
  margin-top: 8px;
  font-size: 11px;
  line-height: 1.55;
  color: var(--el-text-color-placeholder);

  .el-icon {
    flex: 0 0 auto;
    margin-top: 2px;
  }
}

.pr-tpl-error {
  display: flex;
  gap: 6px;
  align-items: flex-start;
  padding: 8px 11px;
  margin-top: 10px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--el-color-danger);
  background: var(--el-color-danger-light-9);
  border: 1px solid var(--el-color-danger-light-5);
  border-radius: 8px;

  .el-icon {
    flex: 0 0 auto;
    margin-top: 2px;
  }
}

.pr-group-title {
  margin-bottom: 10px;
  font-size: 13px;
  font-weight: 600;
  color: var(--el-color-primary);

  &--second {
    padding-top: 14px;
    margin-top: 16px;
    margin-bottom: 10px;
    color: var(--el-text-color-primary);
    border-top: 1px dashed var(--el-border-color-lighter);
  }
}

.pr-form-grid {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 12px 16px;

  &--four {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }

  &--five {
    grid-template-columns: repeat(5, minmax(0, 1fr));
  }
}

.pr-computed {
  display: flex;
  flex-direction: column;
  justify-content: center;
  min-width: 0;
  padding: 5px 11px;
  background: var(--el-color-primary-light-9);
  border: 1px solid var(--el-color-primary-light-7);
  border-radius: 8px;

  &__label {
    display: flex;
    gap: 6px;
    align-items: center;
    justify-content: space-between;
    font-size: 12px;
    font-weight: 500;
    color: var(--el-color-primary);

    :deep(.el-tag) {
      height: 19px;
      padding: 0 6px;
      font-size: 10px;
      transform: scale(0.92);
      transform-origin: right center;
    }
  }

  &__value {
    font-size: 20px;
    font-weight: 700;
    line-height: 1.35;
    color: var(--el-color-primary);
  }

  &__formula {
    overflow: hidden;
    font-size: 10px;
    color: var(--el-text-color-secondary);
    text-overflow: ellipsis;
    white-space: nowrap;
  }
}

.pr-field {
  min-width: 0;

  &__label {
    display: block;
    margin-bottom: 5px;
    overflow: hidden;
    font-size: 12px;
    font-weight: 500;
    color: var(--el-text-color-regular);
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  &__hint {
    margin-top: 4px;
    overflow: hidden;
    font-size: 11px;
    color: var(--el-text-color-placeholder);
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  &.is-invalid {
    :deep(.el-input__wrapper) {
      box-shadow: 0 0 0 1px var(--el-color-danger) inset;
      background: var(--el-color-danger-light-9);
    }

    .pr-field__label {
      color: var(--el-color-danger);
    }
  }

  :deep(.el-input__wrapper) {
    padding-right: 9px;
    border-radius: 7px;
  }

  :deep(.el-input__inner) {
    font-weight: 600;
    color: var(--el-text-color-primary);
    text-align: left;
  }

  :deep(.el-input__suffix) {
    color: var(--el-text-color-placeholder);
  }
}

.pr-unit {
  font-size: 11px;
  font-weight: 400;
  color: var(--el-text-color-placeholder);
}

.pr-issues {
  padding: 10px 14px 9px;
  background: var(--el-color-danger-light-9);
  border: 1px solid var(--el-color-danger-light-5);
  border-radius: 10px;

  &__title {
    display: flex;
    gap: 6px;
    align-items: center;
    margin-bottom: 4px;
    font-size: 13px;
    font-weight: 600;
    color: var(--el-color-danger);
  }
}

.pr-issue {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  padding: 4px 0;
  font-size: 12px;
  line-height: 1.55;
  color: var(--el-text-color-regular);

  & + & {
    border-top: 1px dashed var(--el-border-color-lighter);
  }

  :deep(.el-tag) {
    flex: 0 0 auto;
  }
}

.pr-success {
  border-radius: 10px;
}

.pr-empty-card {
  :deep(.el-empty) {
    padding: 16px 0;
  }
}

.pr-baseline {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 16px;
  align-items: center;
  padding: 10px 16px;
  background: var(--el-fill-color-light);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 10px;

  &__label {
    flex: 0 0 auto;
    padding-right: 14px;
    font-size: 12px;
    font-weight: 600;
    color: var(--el-text-color-secondary);
    border-right: 1px solid var(--el-border-color);
  }

  &__items {
    display: flex;
    flex: 1;
    flex-wrap: wrap;
    gap: 8px 22px;

    > div {
      display: flex;
      gap: 6px;
      align-items: baseline;
      white-space: nowrap;

      span {
        font-size: 12px;
        color: var(--el-text-color-secondary);
      }

      b {
        font-size: 13px;
        font-weight: 600;
        color: var(--el-text-color-primary);
      }
    }
  }
}

.pr-strategies {
  margin-top: 0;
}

.pr-strategy {
  height: 100%;
  border-top: 3px solid var(--el-color-primary);

  &--b {
    border-top-color: var(--el-color-warning);
  }

  :deep(.el-card__body) {
    display: flex;
    flex-direction: column;
    height: 100%;
    padding: 16px;
  }

  &__top {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
    justify-content: space-between;
  }

  &__name {
    display: flex;
    gap: 9px;
    align-items: center;

    h3 {
      margin: 0;
      font-size: 16px;
      font-weight: 600;
      color: var(--el-text-color-primary);
    }
  }

  &__desc {
    margin: 9px 0 12px;
    font-size: 12px;
    line-height: 1.6;
    color: var(--el-text-color-secondary);
  }
}

.pr-pill {
  display: inline-flex;
  align-items: center;
  height: 23px;
  padding: 0 9px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  border-radius: 6px;

  &--a {
    color: var(--el-color-primary);
    background: var(--el-color-primary-light-9);
    border: 1px solid var(--el-color-primary-light-7);
  }

  &--b {
    color: var(--el-color-warning);
    background: var(--el-color-warning-light-9);
    border: 1px solid var(--el-color-warning-light-5);
  }
}

.pr-lock-note {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  padding: 9px 11px;
  margin-bottom: 12px;
  font-size: 12px;
  line-height: 1.65;
  color: var(--el-color-warning);
  background: var(--el-color-warning-light-9);
  border: 1px solid var(--el-color-warning-light-5);
  border-radius: 8px;

  .el-icon {
    flex: 0 0 auto;
    margin-top: 4px;
    font-size: 15px;
  }

  strong,
  b {
    color: var(--el-text-color-primary);
  }
}

.pr-hero {
  display: flex;
  gap: 14px;
  align-items: stretch;
  padding: 12px 14px;
  margin-bottom: 12px;
  background: var(--el-fill-color-lighter);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 10px;

  &__item {
    display: flex;
    flex: 1;
    flex-direction: column;
    gap: 2px;
    min-width: 0;

    small {
      margin-top: 2px;
      overflow: hidden;
      font-size: 11px;
      color: var(--el-text-color-secondary);
      text-overflow: ellipsis;
      white-space: nowrap;
    }
  }

  &__label {
    font-size: 12px;
    color: var(--el-text-color-secondary);
  }

  &__value {
    font-size: 28px;
    font-weight: 700;
    line-height: 1.25;
    letter-spacing: -0.4px;

    &--a {
      color: var(--el-color-primary);
    }

    &--b {
      color: var(--el-color-warning);
    }
  }

  &__divider {
    width: 1px;
    background: var(--el-border-color-lighter);
  }
}

.pr-pairs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  padding: 8px 11px;
  margin-bottom: 12px;
  font-size: 12px;
  background: var(--el-fill-color-lighter);
  border-radius: 8px;

  > div:not(.pr-pair-arrow) {
    display: flex;
    gap: 6px;
    align-items: baseline;

    span {
      color: var(--el-text-color-secondary);
    }

    b {
      font-size: 13px;
      color: var(--el-text-color-primary);
    }
  }

  .pr-pair-arrow {
    color: var(--el-text-color-placeholder);
  }
}

.pr-kv-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 18px;
  margin-top: auto;

  > div {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 8px;
    align-items: baseline;
    justify-content: space-between;
    padding: 8px 0;
    border-bottom: 1px dashed var(--el-border-color-lighter);

    span:first-child {
      font-size: 12px;
      color: var(--el-text-color-secondary);
    }

    b {
      font-size: 13px;
      font-weight: 600;
      color: var(--el-text-color-primary);
    }

    :deep(.el-tag) {
      transform: scale(0.92);
      transform-origin: right center;
    }
  }
}

.pr-room-box {
  padding: 11px 12px;
  margin-top: 12px;
  background: var(--el-color-success-light-9);
  border: 1px solid var(--el-color-success-light-7);
  border-radius: 8px;

  &__head {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 8px;
    align-items: center;
    justify-content: space-between;
  }

  &__title {
    display: flex;
    gap: 6px;
    align-items: center;
    font-size: 12px;
    font-weight: 700;
    color: var(--el-color-success);
  }

  &__numbers {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 30px;
    margin: 6px 0 3px;

    > div {
      display: flex;
      gap: 8px;
      align-items: baseline;
    }

    span {
      font-size: 12px;
      color: var(--el-text-color-secondary);
    }

    strong {
      font-size: 21px;
      font-weight: 700;
      line-height: 1.3;
      color: var(--el-color-success);
    }
  }

  &__formula {
    font-size: 11px;
    line-height: 1.65;
    color: var(--el-text-color-secondary);
  }

  &.is-blocked {
    background: var(--el-color-danger-light-9);
    border-color: var(--el-color-danger-light-5);

    .pr-room-box__title,
    .pr-room-box__numbers strong {
      color: var(--el-color-danger);
    }
  }
}

.pr-formula-box {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  margin-top: 12px;
  color: var(--el-text-color-regular);
  border: 1px dashed var(--el-border-color);
  border-radius: 8px;

  &--a {
    background: var(--el-color-primary-light-9);
    border-color: var(--el-color-primary-light-7);
  }

  &--b {
    background: var(--el-color-warning-light-9);
    border-color: var(--el-color-warning-light-5);
  }

  &__title {
    display: flex;
    gap: 6px;
    align-items: center;
    margin-bottom: 2px;
    font-size: 12px;
    font-weight: 700;
    color: var(--el-text-color-primary);
  }

  &--a {
    .pr-formula-box__title {
      color: var(--el-color-primary);
    }
  }

  &--b {
    .pr-formula-box__title {
      color: var(--el-color-warning);
    }
  }

  code {
    display: block;
    font-family: consolas, "Courier New", monospace;
    font-size: 11.5px;
    line-height: 1.65;
    color: var(--el-text-color-regular);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
}

.pr-detail-wrap {
  overflow-x: auto;
}

.pr-detail {
  width: 100%;
  min-width: 700px;
  font-size: 13px;
  border-collapse: separate;
  border-spacing: 0;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;

  th,
  td {
    padding: 9px 12px;
    text-align: right;
    white-space: nowrap;
    border-bottom: 1px solid var(--el-border-color-lighter);

    &:first-child {
      text-align: left;
      color: var(--el-text-color-regular);
    }

    &:last-child {
      border-right: 0;
    }
  }

  th {
    font-size: 12px;
    font-weight: 600;
    color: var(--el-text-color-secondary);
    background: var(--el-fill-color-light);

    &:first-child {
      color: var(--el-text-color-secondary);
    }

    &.is-a {
      color: var(--el-color-primary);
      background: var(--el-color-primary-light-9);
    }

    &.is-b {
      color: var(--el-color-warning);
      background: var(--el-color-warning-light-9);
    }
  }

  td {
    font-weight: 500;
    color: var(--el-text-color-primary);

    &.is-a {
      background: var(--el-color-primary-light-9);
    }

    &.is-b {
      background: var(--el-color-warning-light-9);
    }
  }

  tbody tr:last-child td {
    border-bottom: 0;
  }

  &__strong td {
    font-weight: 600;
  }

  &__final td {
    font-size: 14px;
    font-weight: 700;
  }
}

.pr-keep {
  display: inline-block;
  padding: 1px 6px;
  margin-left: 4px;
  font-size: 11px;
  font-weight: 500;
  color: var(--el-text-color-secondary);
  background: var(--el-fill-color);
  border-radius: 4px;
}

.pr-summary-tag {
  display: inline-flex;
  align-items: center;
  padding: 4px 10px;
  font-size: 12px;
  font-weight: 600;
  border-radius: 6px;

  &.is-ok {
    color: var(--el-color-success);
    background: var(--el-color-success-light-9);
  }

  &.is-bad {
    color: var(--el-color-danger);
    background: var(--el-color-danger-light-9);
  }
}

.pr-diff-cards {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}

.pr-diff-card {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 11px 13px;
  background: var(--el-fill-color-lighter);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 9px;

  &__label {
    font-size: 12px;
    color: var(--el-text-color-secondary);
  }

  strong {
    font-size: 21px;
    font-weight: 700;
    line-height: 1.35;
    color: var(--el-text-color-primary);
  }

  small {
    font-size: 11px;
    line-height: 1.5;
    color: var(--el-text-color-secondary);
  }

  &--a strong {
    color: var(--el-color-primary);
  }

  &--b strong {
    color: var(--el-color-warning);
  }
}

.pr-compare-table {
  width: 100%;

  :deep(th.el-table__cell) {
    font-weight: 600;
    color: var(--el-text-color-primary);
    background: var(--el-fill-color-light);
  }
}

.pr-insight {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  padding: 10px 12px;
  margin-top: 12px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--el-text-color-regular);
  background: var(--el-color-success-light-9);
  border: 1px solid var(--el-color-success-light-7);
  border-radius: 8px;

  .el-icon {
    flex: 0 0 auto;
    margin-top: 3px;
    font-size: 15px;
    color: var(--el-color-success);
  }

  b {
    color: var(--el-text-color-primary);
  }
}

.pr-aux {
  display: flex;
  flex-wrap: wrap;
  gap: 7px 18px;
  padding-top: 12px;
  margin-top: 12px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  border-top: 1px dashed var(--el-border-color-lighter);

  b {
    margin-left: 2px;
    font-weight: 600;
    color: var(--el-text-color-primary);
  }

  :deep(.el-tag) {
    margin-left: 3px;
    transform: scale(0.92);
  }
}

@media (width <= 1360px) {
  .pr-form-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }

  .pr-form-grid--four {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }

  .pr-diff-cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (width <= 900px) {
  .pr-form-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .pr-head__actions {
    width: 100%;
  }
}

@media (width <= 640px) {
  .pr-form-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .pr-hero {
    flex-direction: column;
  }

  .pr-hero__divider {
    width: auto;
    height: 1px;
  }

  .pr-diff-cards {
    grid-template-columns: minmax(0, 1fr);
  }

  .pr-baseline__label {
    width: 100%;
    padding-right: 0;
    border-right: 0;
  }
}
</style>
