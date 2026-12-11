export default function replayFormat(results) {
  const lines = [];
  for (const result of results) {
    for (const message of result.messages) {
      const ruleId = message.ruleId ?? "";
      lines.push(`${result.filePath}\n${ruleId}: ${message.message}`);
    }
  }
  return lines.length === 0 ? "" : `${lines.join("\n")}\n`;
}
