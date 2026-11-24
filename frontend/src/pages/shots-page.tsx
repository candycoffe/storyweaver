import { StepPlaceholder } from './step-placeholder'

/** 分镜页（设计说明 2.4）：W3 开放，W1 只保留入口与导航。 */
export function ShotsPage() {
  return (
    <StepPlaceholder
      step={4}
      title="分镜"
      description="按镜头拆分，一镜一图一段旁白；不计算时长。"
      milestone="W3"
      planned={[
        '从当前路径生成镜头，缺正文的节点用摘要并标注',
        '旁白改写与画面描述，一镜一图一段旁白',
        '景别／角度／构图／光线字段与正、负向提示词',
        '拖拽排序、拆分、合并；模式 2/3 完整，模式 1 置灰',
      ]}
      previous={{ segment: 'bible', label: '设定集' }}
      next={{ segment: 'export', label: '下一步：导出' }}
    />
  )
}