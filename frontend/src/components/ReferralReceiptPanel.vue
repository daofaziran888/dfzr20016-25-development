<template>
  <section class="receipt-panel" data-testid="referral-panel">
    <header class="rp-head">
      <div class="rp-head-text">
        <h3>分拣转介回执</h3>
        <p>
          接收首页桌面反馈的<strong>原话、机器主题、人工标签</strong>；原反馈编号留作出处，
          落到咨询登记后持有独立咨询编号（如 Q801）。后续标签更正单独记录，需由本咨询显式办理。
        </p>
      </div>
      <button class="btn" type="button" data-testid="refresh-receipts" :disabled="loading" @click="load()">
        {{ loading ? '读取中…' : '刷新回执' }}
      </button>
    </header>

    <p v-if="error" class="rp-error" data-testid="receipt-error">{{ error }}</p>

    <div v-if="loading && !receipts.length" class="rp-muted">正在读取分拣转介回执…</div>

    <div v-if="!loading && !receipts.length" class="rp-empty" data-testid="receipt-empty">
      暂无转介回执。在首页
      <a href="/desk/index.html" data-testid="go-desk">/desk/index.html</a>
      的反馈上点击「转介到咨询登记」，原话与主题就会送达这里。
    </div>

    <article
      v-for="receipt in receipts"
      :key="receipt.id"
      class="receipt-card"
      :class="{ 'is-focused': isFocused(receipt) }"
      :data-testid="`receipt-${receipt.id}`"
      :data-receipt-no="receipt.回执编号"
      :data-inquiry-no="receipt.咨询编号"
      :data-source-feedback="receipt.来源反馈id"
      :data-status="receipt.status"
      :ref="(el) => registerCard(el, receipt)"
    >
      <div class="rp-card-head">
        <div class="rp-title-line">
          <span class="rp-receipt-no" :data-testid="`receipt-no-${receipt.id}`">{{ receipt.回执编号 }}</span>
          <span class="rp-q-no" :data-testid="`receipt-q-${receipt.id}`">
            咨询号 <strong>{{ receipt.咨询编号 }}</strong>
          </span>
          <span class="rp-status-badge" :class="statusClass(receipt.status)" :data-testid="`receipt-status-${receipt.id}`">
            {{ receipt.status }}
          </span>
          <span v-if="receipt.待办更正数" class="rp-pending-pill" :data-testid="`receipt-pending-${receipt.id}`">
            {{ receipt.待办更正数 }} 条更正待办理
          </span>
        </div>
        <div class="rp-head-actions">
          <button
            class="btn ghost"
            type="button"
            :data-testid="`sync-receipt-${receipt.id}`"
            :disabled="busyKey === `sync-${receipt.id}`"
            @click="syncLatest(receipt)"
          >
            同步首页最新标签
          </button>
        </div>
      </div>

      <dl class="rp-grid">
        <div class="rp-cell">
          <dt>出处（原反馈编号）</dt>
          <dd>
            <a
              class="rp-source-link"
              :href="`/desk/index.html?feedback=${receipt.来源反馈id}`"
              :data-testid="`receipt-source-${receipt.id}`"
            >
              首页反馈 #{{ receipt.来源反馈id }}
            </a>
            <span class="rp-alias">（{{ receipt.原反馈编号 }}）</span>
          </dd>
        </div>
        <div class="rp-cell">
          <dt>反馈时间</dt>
          <dd :data-testid="`receipt-feedback-time-${receipt.id}`">{{ receipt.反馈时间 || '—' }}</dd>
        </div>
        <div class="rp-cell">
          <dt>回执接收时间</dt>
          <dd>{{ receipt.接收时间 || '—' }}</dd>
        </div>
        <div class="rp-cell">
          <dt>机器主题（模型建议）</dt>
          <dd :data-testid="`receipt-machine-${receipt.id}`">
            {{ receipt.机器主题 || '证据不足，待人工复核' }}
            <small v-if="typeof receipt.机器分数 === 'number'">
              （相似度 {{ Number(receipt.机器分数).toFixed(3) }}）
            </small>
          </dd>
        </div>
        <div class="rp-cell">
          <dt>人工标签（首页）</dt>
          <dd :data-testid="`receipt-manual-${receipt.id}`">{{ receipt.人工标签 || '尚无人工标签' }}</dd>
        </div>
        <div class="rp-cell rp-cell-topic">
          <dt>Q{{ receipt.咨询编号.replace(/^Q/, '') }} 实际接收的主题</dt>
          <dd>
            <strong class="rp-topic-value" :data-testid="`receipt-topic-${receipt.id}`">
              {{ receipt.接待主题 || '—' }}
            </strong>
            <span class="rp-topic-source">来源：{{ receipt.接收主题来源 }}</span>
            <span class="rp-confirm-state" :data-testid="`receipt-confirm-state-${receipt.id}`">
              {{ receipt.主题确认状态 }}
            </span>
          </dd>
        </div>
      </dl>

      <blockquote class="rp-original" :data-testid="`receipt-text-${receipt.id}`">
        <span class="rp-quote-mark">原话</span>{{ receipt.原话 }}
      </blockquote>

      <div v-if="receipt.更正记录 && receipt.更正记录.length" class="rp-corrections" data-testid="corrections-block">
        <h4>后续标签同步（另有记录，需本咨询办理）</h4>
        <ul class="rp-correction-list">
          <li
            v-for="correction in receipt.更正记录"
            :key="correction.event_id"
            class="rp-correction"
            :data-testid="`correction-${correction.event_id}`"
            :data-state="correction.办理状态"
          >
            <div class="rp-correction-line">
              <span class="rp-correction-flow">
                {{ correction.原主题 || '—' }}
                <span class="rp-arrow">→</span>
                <strong>{{ correction.新主题 }}</strong>
              </span>
              <span class="rp-correction-time">{{ correction.同步时间 }}</span>
              <span class="rp-tag" :class="correction.办理状态 === '待办理' ? 'tag-pending' : 'tag-done'">
                {{ correction.办理状态 }}
              </span>
            </div>
            <div v-if="correction.办理状态 === '待办理'" class="rp-correction-actions">
              <button
                class="btn primary"
                type="button"
                :data-testid="`handle-correction-${correction.event_id}`"
                :disabled="busyKey === correction.event_id"
                @click="handleCorrection(receipt, correction.event_id, 'apply')"
              >
                办理更正并采用「{{ correction.新主题 }}」
              </button>
              <button
                class="btn ghost"
                type="button"
                :data-testid="`ignore-correction-${correction.event_id}`"
                :disabled="busyKey === correction.event_id"
                @click="handleCorrection(receipt, correction.event_id, 'ignore')"
              >
                忽略该更正
              </button>
            </div>
            <p v-else class="rp-muted rp-handled-meta">
              办理决定：{{ correction.办理决定 || correction.办理状态 }}｜办理人：{{ correction.办理人 || '—' }}｜办理时间：{{ correction.办理时间 || '—' }}
            </p>
          </li>
        </ul>
      </div>

      <div class="rp-confirm-bar">
        <label class="rp-confirm-select">
          <span>坐席核实接待主题</span>
          <select
            v-model="topicDrafts[receipt.id]"
            :data-testid="`confirm-select-${receipt.id}`"
          >
            <option value="">请选择主题</option>
            <option v-for="topic in labels" :key="topic" :value="topic">{{ topic }}</option>
          </select>
        </label>
        <button
          class="btn primary"
          type="button"
          :data-testid="`confirm-topic-${receipt.id}`"
          :disabled="busyKey === `confirm-${receipt.id}` || !topicDrafts[receipt.id]"
          @click="confirmTopic(receipt)"
        >
          人工确认接待主题
        </button>
      </div>

      <details class="rp-history" open>
        <summary data-testid="history-toggle">办理历史（{{ receipt.事件历史.length }} 条）</summary>
        <ol class="rp-timeline">
          <li
            v-for="(event, index) in receipt.事件历史"
            :key="event.event_id || `${receipt.id}-${index}`"
            class="rp-event"
            :data-testid="`history-${receipt.id}-${index}`"
            :data-type="event.类型"
          >
            <div class="rp-event-head">
              <span class="rp-event-type" :class="eventTypeClass(event.类型)">{{ event.类型 }}</span>
              <span class="rp-event-time">{{ event.时间 }}</span>
              <span v-if="event.操作人" class="rp-event-operator">{{ event.操作人 }}</span>
              <span v-if="event.办理状态" class="rp-event-state" :class="event.办理状态 === '待办理' ? 'tag-pending' : 'tag-done'">
                {{ event.办理状态 }}
              </span>
            </div>
            <p class="rp-event-desc">{{ event.说明 }}</p>
            <p v-if="event.主题" class="rp-event-topic">接待/判定主题：{{ event.主题 }}</p>
          </li>
        </ol>
      </details>
    </article>
  </section>
</template>

<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from 'vue'

import { request } from '@/api/client'
import type { ReferralListResult, ReferralReceipt } from '@/data/types'

const props = defineProps<{
  /** 从首页带过来的定位值：咨询编号（Q801）或来源反馈 id（19）或回执编号。 */
  focus?: string
  /** 外部通用动作完成后递增，触发面板重新拉取。 */
  refreshTick?: number
}>()

const receipts = ref<ReferralReceipt[]>([])
const labels = ref<string[]>([])
const loading = ref(false)
const error = ref('')
const busyKey = ref('')
const topicDrafts = ref<Record<number, string>>({})
const cardEls = new Map<number, HTMLElement>()

function registerCard(el: Element | unknown, receipt: ReferralReceipt) {
  if (el instanceof HTMLElement) cardEls.set(receipt.id, el)
}

function isFocused(receipt: ReferralReceipt): boolean {
  const focus = props.focus?.trim()
  if (!focus) return false
  return (
    receipt.咨询编号 === focus ||
    receipt.回执编号 === focus ||
    String(receipt.来源反馈id) === focus ||
    `#${receipt.来源反馈id}` === focus
  )
}

function statusClass(status: string): string {
  if (status === '待处理更正') return 'badge-warn'
  if (status === '已确认') return 'badge-ok'
  if (status === '待复核') return 'badge-review'
  return 'badge-info'
}

function eventTypeClass(type: string): string {
  if (type === '首页标签更正') return 'event-correction'
  if (type === '更正办理') return 'event-handled'
  if (type === '工作台人工确认' || type === '工作台人工复核') return 'event-manual'
  return 'event-receive'
}

async function load(scrollToFocus = false): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const response = await request('/api/triage/referrals')
    if (!response.ok) throw new Error(`回执读取失败（${response.status}）`)
    const data = (await response.json()) as ReferralListResult
    receipts.value = data.items ?? []
    labels.value = data.labels ?? []
    for (const receipt of receipts.value) {
      if (!topicDrafts.value[receipt.id]) {
        topicDrafts.value[receipt.id] = receipt.当前主题 || receipt.接待主题 || ''
      }
    }
    if (scrollToFocus && props.focus?.trim()) {
      await nextTick()
      const target = receipts.value.find(isFocused)
      const el = target ? cardEls.get(target.id) : undefined
      el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '回执读取失败'
  } finally {
    loading.value = false
  }
}

async function postAction(path: string, body: Record<string, string>): Promise<ReferralReceipt | null> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  if (!response.ok) {
    const data = await response.json().catch(() => ({})) as { detail?: string }
    throw new Error(typeof data.detail === 'string' ? data.detail : `操作失败（${response.status}）`)
  }
  const data = (await response.json()) as { receipt?: ReferralReceipt }
  return data.receipt ?? null
}

async function runBusy(key: string, task: () => Promise<void>): Promise<void> {
  if (busyKey.value) return
  busyKey.value = key
  error.value = ''
  try {
    await task()
    await load()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '操作失败'
  } finally {
    busyKey.value = ''
  }
}

function syncLatest(receipt: ReferralReceipt): void {
  void runBusy(`sync-${receipt.id}`, async () => {
    await postAction(`/api/triage/referrals/${receipt.id}/sync`, {})
  })
}

function confirmTopic(receipt: ReferralReceipt): void {
  const topic = topicDrafts.value[receipt.id]
  if (!topic) {
    error.value = '请先选择要确认的接待主题'
    return
  }
  void runBusy(`confirm-${receipt.id}`, async () => {
    await postAction(`/api/triage/referrals/${receipt.id}/confirm`, {
      topic,
      operator: '工作台坐席',
    })
  })
}

function handleCorrection(receipt: ReferralReceipt, eventId: string, decision: 'apply' | 'ignore'): void {
  void runBusy(eventId, async () => {
    await postAction(
      `/api/triage/referrals/${receipt.id}/corrections/${encodeURIComponent(eventId)}/handle`,
      { decision, operator: '工作台坐席' },
    )
  })
}

watch(
  () => props.refreshTick,
  () => void load(),
)

onMounted(() => void load(true))
</script>

<style scoped>
.receipt-panel {
  margin: 18px 0 22px;
  padding: 18px 20px;
  background: #fff;
  border: 1px solid var(--border, #cfdbd5);
  border-radius: 12px;
}
.rp-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 12px;
}
.rp-head-text h3 {
  margin: 0 0 6px;
  font-size: 19px;
  color: #173c32;
}
.rp-head-text p {
  margin: 0;
  font-size: 13px;
  color: var(--muted, #50665e);
  max-width: 820px;
}
.rp-error {
  color: #b42318;
  font-size: 13px;
  margin: 8px 0;
}
.rp-muted {
  color: var(--muted, #50665e);
  font-size: 13px;
}
.rp-empty {
  border: 1px dashed #9eafa4;
  border-radius: 10px;
  padding: 22px;
  text-align: center;
  color: var(--muted, #50665e);
  font-size: 14px;
  background: #f7faf8;
}
.rp-empty a {
  color: #175849;
  font-weight: 700;
}
.receipt-card {
  border: 1px solid var(--border, #cfdbd5);
  border-radius: 10px;
  padding: 16px 18px;
  margin-top: 14px;
  background: #fcfdfc;
  scroll-margin-top: 90px;
}
.receipt-card.is-focused {
  border-color: #ab6e29;
  box-shadow: 0 0 0 3px rgb(171 110 41 / 18%);
  background: #fffdf8;
}
.rp-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.rp-title-line {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.rp-receipt-no {
  font-family: 'IBM Plex Mono', monospace;
  font-size: 13px;
  color: #50665e;
  background: #e6ede7;
  border-radius: 6px;
  padding: 3px 8px;
}
.rp-q-no {
  font-size: 15px;
  color: #173c32;
}
.rp-q-no strong {
  font-family: 'IBM Plex Mono', monospace;
  font-size: 18px;
  color: #175849;
}
.rp-status-badge,
.rp-tag {
  display: inline-block;
  font-size: 12px;
  font-weight: 700;
  border-radius: 999px;
  padding: 2px 10px;
  white-space: nowrap;
}
.badge-review {
  background: #fdf0dd;
  color: #9a5b13;
}
.badge-info {
  background: #e3edf7;
  color: #1d4e89;
}
.badge-warn {
  background: #fde8e4;
  color: #a22b28;
}
.badge-ok {
  background: #e2f2e6;
  color: #1d6b3a;
}
.rp-pending-pill {
  font-size: 12px;
  font-weight: 700;
  color: #a22b28;
  background: #fde8e4;
  border-radius: 999px;
  padding: 2px 10px;
}
.rp-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 10px 18px;
  margin: 0;
}
.rp-cell dt {
  font-size: 12px;
  color: var(--muted, #50665e);
  margin-bottom: 2px;
}
.rp-cell dd {
  margin: 0;
  font-size: 14px;
  color: #192e27;
  overflow-wrap: anywhere;
}
.rp-cell-topic {
  grid-column: span 2;
}
.rp-source-link {
  color: #175849;
  font-weight: 700;
  text-decoration: none;
  border-bottom: 1px solid #9fc4b4;
}
.rp-alias {
  color: var(--muted, #50665e);
  font-size: 12px;
}
.rp-topic-value {
  font-size: 16px;
  color: #163e32;
}
.rp-topic-source {
  margin-left: 8px;
  font-size: 12px;
  color: var(--muted, #50665e);
}
.rp-confirm-state {
  display: block;
  margin-top: 2px;
  font-size: 12px;
  color: #8a5a17;
}
.rp-original {
  margin: 12px 0 0;
  padding: 12px 14px;
  background: #f4f7f4;
  border-left: 4px solid #708c70;
  border-radius: 0 8px 8px 0;
  font-size: 14px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.rp-quote-mark {
  display: inline-block;
  margin-right: 8px;
  font-weight: 700;
  color: #175849;
}
.rp-corrections {
  margin-top: 14px;
  border: 1px solid #f0d2cc;
  background: #fff7f5;
  border-radius: 10px;
  padding: 12px 14px;
}
.rp-corrections h4 {
  margin: 0 0 8px;
  font-size: 14px;
  color: #8c2f24;
}
.rp-correction-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.rp-correction {
  background: #fff;
  border: 1px solid #f0d2cc;
  border-radius: 8px;
  padding: 10px 12px;
}
.rp-correction[data-state='待办理'] {
  border-color: #d98b7e;
  box-shadow: inset 3px 0 0 #c0563f;
}
.rp-correction-line {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 14px;
}
.rp-correction-flow .rp-arrow {
  margin: 0 6px;
  color: #a22b28;
  font-weight: 700;
}
.rp-correction-time {
  color: var(--muted, #50665e);
  font-size: 12px;
  font-family: 'IBM Plex Mono', monospace;
}
.tag-pending {
  background: #fde8e4;
  color: #a22b28;
}
.tag-done {
  background: #e2f2e6;
  color: #1d6b3a;
}
.rp-correction-actions {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 10px;
}
.rp-handled-meta {
  margin: 8px 0 0;
}
.rp-confirm-bar {
  display: flex;
  align-items: flex-end;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 14px;
  padding: 12px 14px;
  background: #f4f7f4;
  border: 1px solid var(--border, #cfdbd5);
  border-radius: 10px;
}
.rp-confirm-select {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--muted, #50665e);
  min-width: 220px;
  flex: 1;
  max-width: 360px;
}
.rp-confirm-select select {
  font: inherit;
  padding: 8px 10px;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  background: #fff;
  color: #192e27;
}
.rp-history {
  margin-top: 14px;
  border-top: 1px solid var(--border, #cfdbd5);
  padding-top: 10px;
}
.rp-history summary {
  cursor: pointer;
  font-size: 14px;
  font-weight: 700;
  color: #173c32;
}
.rp-timeline {
  list-style: none;
  margin: 10px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.rp-event {
  border-left: 3px solid #9fc4b4;
  background: #f7faf8;
  border-radius: 0 8px 8px 0;
  padding: 8px 12px;
}
.rp-event[data-type='首页标签更正'] {
  border-left-color: #c0563f;
  background: #fff7f5;
}
.rp-event[data-type='更正办理'] {
  border-left-color: #2f7d4f;
  background: #f4faf6;
}
.rp-event[data-type='工作台人工确认'],
.rp-event[data-type='工作台人工复核'] {
  border-left-color: #2f5d8a;
  background: #f5f8fc;
}
.rp-event-head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 12px;
}
.rp-event-type {
  font-weight: 700;
  border-radius: 6px;
  padding: 1px 8px;
  background: #e6ede7;
  color: #344e40;
}
.event-correction {
  background: #fde8e4 !important;
  color: #a22b28 !important;
}
.event-handled {
  background: #e2f2e6 !important;
  color: #1d6b3a !important;
}
.event-manual {
  background: #e3edf7 !important;
  color: #1d4e89 !important;
}
.rp-event-time {
  color: var(--muted, #50665e);
  font-family: 'IBM Plex Mono', monospace;
}
.rp-event-operator {
  color: #344e40;
}
.rp-event-desc {
  margin: 4px 0 0;
  font-size: 13px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}
.rp-event-topic {
  margin: 2px 0 0;
  font-size: 12px;
  color: #344e40;
}
@media (max-width: 720px) {
  .receipt-panel {
    padding: 14px;
  }
  .rp-cell-topic {
    grid-column: span 1;
  }
  .rp-head {
    flex-direction: column;
  }
}
</style>
