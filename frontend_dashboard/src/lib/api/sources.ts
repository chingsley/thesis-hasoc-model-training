export const MOCK_PREFIX = 'mock'

export function prefixMockId(id: string): string {
  if (id.startsWith(`${MOCK_PREFIX}_`)) return id
  return `${MOCK_PREFIX}_${id}`
}

export function prefixMockMessage(message: string): string {
  if (message.startsWith(`${MOCK_PREFIX} `)) return message
  return `${MOCK_PREFIX} ${message}`
}

