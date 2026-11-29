/** 轻量 toast：不引入通知库，固定右下角显示后由调用方定时清空。 */
export function Toast({ message }: { message: string | null }) {
  if (!message) {
    return null
  }
  return (
    <div
      role="status"
      className="fixed bottom-4 right-4 z-50 max-w-sm rounded-md border bg-card px-4 py-2 text-sm shadow-lg"
    >
      {message}
    </div>
  )
}