import { createContext, useContext } from 'react'

export type ToastKind = 'info' | 'success' | 'error'

export const ToastContext = createContext<(message: string, kind?: ToastKind) => void>(() => {})

/** Show a short confirmation: toast('Réponse copiée.', 'success'). */
export function useToast() {
  return useContext(ToastContext)
}
