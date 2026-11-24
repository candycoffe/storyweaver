import { StepPlaceholder } from './step-placeholder'

/** 设定集页（设计说明 2.3）：W3 开放，W1 只保留入口与导航。 */
export function BiblePage() {
  return (
    <StepPlaceholder
      step={3}
      title="设定集"
      description="人物、场景、道具卡与三视图／多视角提示词。"
      milestone="W3"
      planned={[
        '人物 / 场景 / 道具三类卡片，可新增、编辑、删除',
        '三视图（正面／侧面／背面）与场景多视角提示词',
        '参考图上传与预览，作为生图一致性锚点',
        'AI 生成设定描述，分镜页引用这些卡片',
      ]}
      previous={{ segment: 'tree', label: '故事树' }}
      next={{ segment: 'shots', label: '下一步：分镜' }}
    />
  )
}