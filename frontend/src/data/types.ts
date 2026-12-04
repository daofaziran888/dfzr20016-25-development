/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
  /** 登记表单中必填的字段；缺省时取前三个字段。 */
  requiredFields?: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

/** 分拣转介回执中的一条后续标签同步/更正记录。 */
export type ReferralCorrection = {
  event_id: string
  类型?: string
  来源反馈id?: number
  原主题?: string | null
  新主题?: string | null
  同步时间?: string
  同步原因?: string
  办理状态: string
  办理决定?: string | null
  办理人?: string | null
  办理时间?: string | null
  [key: string]: unknown
}

/** 回执办理历史事件（转介接收 / 首页标签更正 / 工作台人工确认 / 更正办理）。 */
export type ReferralEvent = {
  event_id?: string
  类型: string
  时间: string
  操作人?: string
  主题?: string | null
  原主题?: string | null
  说明: string
  办理状态?: string
  关联动作?: string
  关联更正?: string
  [key: string]: unknown
}

/** 分拣转介回执：首页反馈 #id 的原话、机器主题、人工标签落到咨询登记后的台账。 */
export type ReferralReceipt = {
  id: number
  回执编号: string
  咨询编号: string
  咨询id: number
  来源反馈id: number
  原话: string
  机器主题: string | null
  人工标签: string | null
  反馈时间: string
  接收时间: string
  接待主题: string | null
  接收主题来源: string
  当前主题: string | null
  主题确认状态: string
  status: string
  回执状态: string
  更正记录: ReferralCorrection[]
  事件历史: ReferralEvent[]
  待办更正数?: number
  [key: string]: unknown
}

export type ReferralListResult = {
  ok?: boolean
  items: ReferralReceipt[]
  total: number
  labels: string[]
}

export type ReferralActionResult = {
  ok: boolean
  message: string
  receipt: ReferralReceipt
  entry?: ReferralReceipt
}
