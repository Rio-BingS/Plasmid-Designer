// 本文件由 api/index.ts 按域拆分而来（纯搬运）：index.ts 保留 re-export 兼容层，
// 新代码请直接从 '@/api/<域>' 导入。

import { api, saveBlobResponse } from './client'
import type {
  BatchDesignRequestPayload, BatchProgress, BatchSubmitResponse
} from '@/types'

export interface BatchHistorySummary {
  batch_id: string
  total: number
  completed: number
  failed: number
  status: string
  created_at: string | null
  completed_at: string | null
  sequence_preview: string[]
}

export async function listBatchDesigns(limit = 20): Promise<BatchHistorySummary[]> {
  const response = await api.get('/design/batch', { params: { limit } })
  return Array.isArray(response.data?.items) ? response.data.items : []
}

export async function deleteBatchDesign(batchId: string): Promise<{ deleted: boolean; batch_id: string; deleted_designs: number }> {
  const response = await api.delete(`/design/batch/${encodeURIComponent(batchId)}`)
  return response.data
}

export async function submitBatchDesign(request: BatchDesignRequestPayload): Promise<BatchSubmitResponse> {
  const response = await api.post('/design/batch', request)
  return response.data
}

export async function getBatchProgress(batchId: string): Promise<BatchProgress> {
  const response = await api.get(`/design/batch/${encodeURIComponent(batchId)}`)
  return response.data
}

export async function getBatchReport(batchId: string): Promise<Record<string, unknown>> {
  const response = await api.get(`/design/batch/${encodeURIComponent(batchId)}/report`)
  return response.data
}

export async function downloadBatchResults(batchId: string): Promise<void> {
  const response = await api.get(`/design/batch/${encodeURIComponent(batchId)}/download`, { responseType: 'blob' })
  await saveBlobResponse(response, `${batchId}_results.zip`)
}

/** 合并引物订购表：整批所有引物汇总成一张 TSV（按基因分组核对订购单） */
export async function downloadBatchPrimers(batchId: string): Promise<void> {
  const response = await api.get(`/design/batch/${encodeURIComponent(batchId)}/download/primers`, { responseType: 'blob' })
  await saveBlobResponse(response, `${batchId}_all_primers.tsv`)
}

/** 表格上传解析（.xlsx/.xlsm/.csv/.tsv → 批量序列清单；后端 openpyxl 解析） */
export async function parseSpreadsheetFile(
  file: File, sequenceType: 'amino_acid' | 'dna'
): Promise<{ sequences: SpreadsheetRow[]; count: number }> {
  const form = new FormData()
  form.append('file', file)
  // Content-Type 由浏览器生成（含 boundary），不硬编码（见 api/client.ts 约定）
  const response = await api.post(
    `/design/batch/parse-spreadsheet?sequence_type=${sequenceType}`, form,
  )
  return response.data
}

/** 表格上传的单行：params 来自参数列（alias 已在后端归一为标准枚举字符串） */
export interface SpreadsheetRow {
  name: string
  sequence: string
  named?: boolean
  params?: {
    vector?: string
    /** 载体来源：library=载体库；inline=自己上传载体（批量上传的载体池） */
    vector_source?: 'library' | 'inline'
    cloning_method?: string
    insert_source?: string
    gibson_linearization?: string
    linearization?: string
    enzyme?: string
    enzyme_5?: string
    enzyme_3?: string
    insert_direction?: string
    direction?: string
    target_species?: string
    species?: string
    /** 排除酶切位点（多列合并） */
    exclude_enzymes?: string[]
    upstream_flank?: string
    downstream_flank?: string
    homology_arm?: number
    homology_arm_5?: string
    homology_arm_3?: string
    optimize_codons?: boolean
    codon_strategy?: 'max_cai' | 'harmonize'
    codon_profile?: 'genomic' | 'high_expression'
    keep_restriction_sites?: boolean
    design_backbone_primers?: boolean
  }
}

/** 批量上传表格模板 .xlsx（simple=两列统一参数 / complex=含参数列逐行覆盖） */
export async function downloadBatchTemplate(variant: 'simple' | 'complex'): Promise<void> {
  const response = await api.get('/design/batch/template', {
    responseType: 'blob',
    params: { variant },
  })
  const filename = variant === 'simple'
    ? 'batch_sequences_template_simple.xlsx'
    : 'batch_sequences_template.xlsx'
  await saveBlobResponse(response, filename)
}


// 载体序列下载
