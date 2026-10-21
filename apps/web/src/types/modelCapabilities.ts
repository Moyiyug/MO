export interface ModelCapabilityFlags {
  text: boolean
  reasoning: boolean
  vision: boolean
  video: boolean
  tool_calling: boolean
  json_mode: boolean
  long_context: boolean
}

export interface ModelProfilePublic {
  id: string
  provider: string
  model_name: string
  capabilities: ModelCapabilityFlags
  has_api_key: boolean
  default_temperature: number | null
}

export interface ModelCapabilitiesResponse {
  profiles: ModelProfilePublic[]
  default_routes: Record<string, string>
  /** Optional role → profile id map (thinking / fast / vision / embedding). */
  roles?: Record<string, string>
}
