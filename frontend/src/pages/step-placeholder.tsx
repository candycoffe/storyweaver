interface StepPlaceholderProps {
  title: string
  description: string
}

/** 第 4 轮只搭壳；各步骤内容由 5–7 轮接入。 */
export function StepPlaceholder({ title, description }: StepPlaceholderProps) {
  return (
    <section className="space-y-3">
      <div>
        <h2 className="text-xl font-semibold">{title}</h2>
        <p className="mt-1 text-sm text-muted-foreground">{description}</p>
      </div>
      <div className="rounded-xl border border-dashed bg-card/60 p-12 text-center text-sm text-muted-foreground">
        页面骨架已就绪，内容将在后续步骤接入。
      </div>
    </section>
  )
}