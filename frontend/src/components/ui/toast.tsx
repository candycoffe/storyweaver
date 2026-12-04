/** 轻量 toast：不引入通知库，固定右下角显示后由调用方定时清空。 */
export function Toast({ message }: { message: string | null }) {
  if (!message) {
    return null
  }
  return (
    <div
      role="status"
      className="fixed bottom-5 left-1/2 z-50 w-[calc(100%-2rem)] max-w-sm -translate-x-1/2 rounded-lg border bg-card px-4 py-2.5 text-center text-sm shadow-lg sm:left-auto sm:right-5 sm:translate-x-0 sm:text-left"
    >
      {message}
    </div>
  )
}