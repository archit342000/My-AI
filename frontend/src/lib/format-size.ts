/**
 * A file size the way a list row says it: whole bytes under 1 KB, then KB and MB rounded up so that a file never reads
 * as empty ("2 KB", "1 KB", "1.4 MB").
 */
export function fileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.ceil(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
