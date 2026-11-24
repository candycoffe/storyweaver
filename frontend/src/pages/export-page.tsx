import { StepPlaceholder } from './step-placeholder'

/** 导出页（设计说明 2.5）：W3 开放，W1 只保留入口与导航。 */
export function ExportPage() {
  return (
    <StepPlaceholder
      step={5}
      title="导出"
      description="只导出当前选中路径；Markdown + JSON。"
      milestone="W3"
      planned={[
        '导出前完整性检查：缺正文、缺设定、缺提示词只提示不阻止',
        'Markdown 预览与 .md / .json 下载',
        '未选分支不进入文档，缺正文处明确标注',
        '豆包／即梦操作说明与一致性检查清单',
      ]}
      previous={{ segment: 'shots', label: '分镜' }}
    />
  )
}