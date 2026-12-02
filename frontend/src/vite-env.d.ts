/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Origin of the DealTrace API when it is not served from the same origin (empty: /api through the Vite proxy). */
  readonly VITE_API_BASE_URL?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
