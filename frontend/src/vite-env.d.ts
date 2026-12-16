/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Origin of the DealTrace API when it is not served from the same origin (empty: /api through the Vite proxy). */
  readonly VITE_API_BASE_URL?: string
  /** This computer's Wi-Fi address when the dev server runs with --host (vite.config.ts); empty otherwise. */
  readonly VITE_LAN_IP?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
