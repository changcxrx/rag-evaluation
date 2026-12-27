export interface AdapterInfo {
  name: string;
  display_name: string;
  description: string;
  contract_version: string;
  auth_types: string[];
  requirements: string;
  capabilities: Record<string, { supported: boolean; reason?: string; source?: string }>;
}
