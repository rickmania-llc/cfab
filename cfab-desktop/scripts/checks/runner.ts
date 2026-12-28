/** Runs named checks for the plain-Node harnesses. A first argument runs only the checks whose names contain it. */

export type Definition = [string, () => void | Promise<void>]

interface Result { name: string; detail?: string }

async function runOne([name, check]: Definition): Promise<Result> {
  try {
    await check()
    return { name }
  } catch (error) {
    return { name, detail: error instanceof Error ? error.message : String(error) }
  }
}

export async function runHarness(harness: string, definitions: Definition[], cleanUp?: () => Promise<void>): Promise<void> {
  const wanted = process.argv[2]
  const chosen = wanted ? definitions.filter(([name]) => name.includes(wanted)) : definitions
  const results: Result[] = []
  for (const definition of chosen) results.push(await runOne(definition))
  await cleanUp?.()
  for (const { name, detail } of results) {
    if (detail !== undefined) console.log(`[FAIL] ${name}\n       ${detail}`)
  }
  const passed = results.filter((result) => result.detail === undefined).length
  console.log(JSON.stringify({ harness, passed, total: results.length }))
  if (passed !== results.length || results.length === 0) process.exitCode = 1
}
