import type { Annotation } from '../../api/workspace'

/**
 * Undo/redo as reversible commands over annotations (docs/01 §3.1). Each command maps to
 * idempotent sync operations keyed by the annotation's client UUID, so replaying after a
 * network failure never duplicates objects.
 */
export type Command =
  | { kind: 'add'; annotation: Annotation }
  | { kind: 'delete'; annotation: Annotation }
  | { kind: 'modify'; before: Annotation; after: Annotation }

export type Effect = { upsert: Annotation } | { remove: Annotation }

function apply(cmd: Command): Effect {
  switch (cmd.kind) {
    case 'add':
      return { upsert: cmd.annotation }
    case 'delete':
      return { remove: cmd.annotation }
    case 'modify':
      return { upsert: cmd.after }
  }
}

function revert(cmd: Command): Effect {
  switch (cmd.kind) {
    case 'add':
      return { remove: cmd.annotation }
    case 'delete':
      return { upsert: cmd.annotation }
    case 'modify':
      return { upsert: cmd.before }
  }
}

export class CommandHistory {
  private done: Command[] = []
  private undone: Command[] = []

  private readonly limit: number

  constructor(limit = 200) {
    this.limit = limit
  }

  /** Record a command the user just performed; returns its effect. */
  push(cmd: Command): Effect {
    this.done.push(cmd)
    if (this.done.length > this.limit) this.done.shift()
    this.undone = []
    return apply(cmd)
  }

  undo(): Effect | null {
    const cmd = this.done.pop()
    if (!cmd) return null
    this.undone.push(cmd)
    return revert(cmd)
  }

  redo(): Effect | null {
    const cmd = this.undone.pop()
    if (!cmd) return null
    this.done.push(cmd)
    return apply(cmd)
  }

  get canUndo(): boolean {
    return this.done.length > 0
  }

  get canRedo(): boolean {
    return this.undone.length > 0
  }
}
