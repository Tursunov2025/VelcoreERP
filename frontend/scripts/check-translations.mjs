import { LOCALES } from "../src/i18n/translations.js";

function flatten(value, prefix = "", result = new Map()) {
  for (const [key, child] of Object.entries(value)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (child && typeof child === "object") flatten(child, path, result);
    else result.set(path, child);
  }
  return result;
}

function params(value) {
  return [...String(value).matchAll(/{{\s*([\w.]+)\s*}}/g)].map((match) => match[1]).sort().join(",");
}

const uz = flatten(LOCALES.uz);
const ru = flatten(LOCALES.ru);
const errors = [];
for (const key of new Set([...uz.keys(), ...ru.keys()])) {
  if (!uz.has(key)) errors.push(`Missing uz: ${key}`);
  if (!ru.has(key)) errors.push(`Missing ru: ${key}`);
  if (uz.has(key) && !String(uz.get(key)).trim()) errors.push(`Empty uz: ${key}`);
  if (ru.has(key) && !String(ru.get(key)).trim()) errors.push(`Empty ru: ${key}`);
  if (uz.has(key) && ru.has(key) && params(uz.get(key)) !== params(ru.get(key))) errors.push(`Parameter mismatch: ${key}`);
}
if (errors.length) {
  console.error(errors.slice(0, 100).join("\n"));
  console.error(`Translation parity failed with ${errors.length} issue(s).`);
  process.exit(1);
}
console.log(`Translation parity passed: ${uz.size} keys in uz and ru.`);
