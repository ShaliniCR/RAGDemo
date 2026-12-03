// On Windows, a terminal opened at "c:\" instead of "C:\" makes Vitest load itself twice and fail.
import { spawnSync } from 'node:child_process'

const cwd = process.cwd().replace(/^[a-z]:/, (drive) => drive.toUpperCase())
process.chdir(cwd)
const run = spawnSync(process.execPath, ['node_modules/vitest/vitest.mjs', 'run'], { cwd, stdio: 'inherit' })
process.exit(run.status ?? 1)
