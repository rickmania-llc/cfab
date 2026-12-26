// The project's test tracks: each an id, a label and the values its placeholders resolve to, with the run
// that holds it, if any.
import { useState } from 'react'
import { AlertTriangle, Plus, Trash2 } from 'lucide-react'
import type { FactoryRunSummary } from '../../../shared/types/factory'
import type { TestConfig } from '../../../shared/types/knowledge'
import { isPaused, isTerminal } from '../../../shared/runStatus'
import { cx } from '../../components/shared/classNames'
import { useFactoryRuns } from '../../factory/useFactory'
import {
  addTrack,
  duplicateNames,
  patchTrack,
  removeTrack,
  trackRows,
  trackValues,
  valuesFromRows,
  type RefusalTarget
} from './testConfigModel'
import './testConfigTab.css'

// A track is held by any run of this project that is not terminal, unknown and paused runs included.
function holderOf(runs: readonly FactoryRunSummary[], projectId: string, trackId: string): FactoryRunSummary | undefined {
  return runs.find(
    (run) => run.project_name === projectId && !isTerminal(run.status) && run.test_track?.id === trackId && trackId !== ''
  )
}

function holderState(run: FactoryRunSummary): string {
  if (isPaused(run)) return 'paused'
  if (run.status === 'unknown') return 'unknown'
  return 'running'
}

export interface TracksEditorProps {
  projectId: string
  config: TestConfig
  highlight: RefusalTarget | null
  onChange: (config: TestConfig) => void
}

export function TracksEditor({ projectId, config, highlight, onChange }: TracksEditorProps) {
  const { data } = useFactoryRuns()
  const runs = data?.runs ?? []
  // The rows being edited, kept while the config still holds the values they wrote, so a name that passes
  // through another row's name mid-typing never merges the two rows.
  const [edited, setEdited] = useState<Record<number, { rows: Array<[string, string]>; values: unknown }>>({})
  const tracks = trackRows(config).map((track, index) => {
    const own = edited[index]
    return own && own.values === trackValues(config, index) ? { ...track, values: own.rows } : track
  })
  const refused = highlight?.key === 'tracks'

  function setValues(index: number, rows: Array<[string, string]>): void {
    const values = valuesFromRows(rows)
    setEdited((current) => ({ ...current, [index]: { rows, values } }))
    onChange(patchTrack(config, index, { values }))
  }

  return (
    <div className={cx('cfab-test-config__group', refused && highlight?.index === null && 'cfab-test-config__refused')}>
      <div className="cfab-test-config__group-header">
        <span className="cfab-test-config__group-title">Tracks</span>
        <span className="cfab-test-config__group-description">
          The test environments a run can be tested on; the deploy and e2e instructions use their values as {'{NAME}'}{' '}
          placeholders. A run copies the test config when it starts; a run already going keeps the values it started with.
        </span>
      </div>
      <div className="cfab-test-config__tracks">
        {tracks.map((track, index) => {
          const holder = holderOf(runs, projectId, track.id)
          const duplicates = duplicateNames(track.values)
          const outlined = (field: string) => refused && highlight?.index === index && highlight.field === field
          return (
            <div
              key={index}
              className={cx(
                'cfab-test-config__track',
                refused && highlight?.index === index && highlight.field === null && 'cfab-test-config__refused'
              )}
            >
              <div className="cfab-test-config__row">
                <input
                  type="text"
                  aria-label={`Track ${index + 1} id`}
                  placeholder="id"
                  spellCheck={false}
                  className={cx('cfab-test-config__input cfab-test-config__input--short', outlined('id') && 'cfab-test-config__refused')}
                  value={track.id}
                  onChange={(event) => onChange(patchTrack(config, index, { id: event.target.value }))}
                />
                <input
                  type="text"
                  aria-label={`Track ${index + 1} label`}
                  placeholder="label"
                  className={cx('cfab-test-config__input', outlined('label') && 'cfab-test-config__refused')}
                  value={track.label}
                  onChange={(event) => onChange(patchTrack(config, index, { label: event.target.value }))}
                />
                <button
                  type="button"
                  className="cfab-test-config__row-remove"
                  aria-label={`Remove track ${index + 1}`}
                  onClick={() => onChange(removeTrack(config, index))}
                >
                  <Trash2 size={13} />
                </button>
              </div>
              {holder && (
                <p className="cfab-test-config__held">
                  Held by {holder.run_id.slice(0, 8)} ({holderState(holder)})
                </p>
              )}
              <div className={cx('cfab-test-config__values', outlined('values') && 'cfab-test-config__refused')}>
                {track.values.map(([name, value], valueIndex) => (
                  <div key={valueIndex} className="cfab-test-config__row">
                    <input
                      type="text"
                      aria-label={`Track ${index + 1} value ${valueIndex + 1} name`}
                      placeholder="NAME"
                      spellCheck={false}
                      className="cfab-test-config__input cfab-test-config__input--short"
                      value={name}
                      onChange={(event) =>
                        setValues(
                          index,
                          track.values.map((entry, position) => (position === valueIndex ? [event.target.value, entry[1]] : entry))
                        )
                      }
                    />
                    <input
                      type="text"
                      aria-label={`Track ${index + 1} value ${valueIndex + 1}`}
                      placeholder="value"
                      spellCheck={false}
                      className="cfab-test-config__input"
                      value={value}
                      onChange={(event) =>
                        setValues(
                          index,
                          track.values.map((entry, position) => (position === valueIndex ? [entry[0], event.target.value] : entry))
                        )
                      }
                    />
                    <button
                      type="button"
                      className="cfab-test-config__row-remove"
                      aria-label={`Remove value ${valueIndex + 1} of track ${index + 1}`}
                      onClick={() => setValues(index, track.values.filter((_, position) => position !== valueIndex))}
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                ))}
                <button
                  type="button"
                  className="cfab-test-config__add"
                  onClick={() => setValues(index, [...track.values, [nextValueName(track.values), '']])}
                >
                  <Plus size={13} /> Add value
                </button>
                {duplicates.size > 0 && (
                  <p className="cfab-test-config__warning">
                    <AlertTriangle size={12} /> More than one value is named{' '}
                    {[...duplicates].map((name) => (name ? name : '(empty)')).join(', ')}: only the first is saved.
                  </p>
                )}
              </div>
            </div>
          )
        })}
      </div>
      <button type="button" className="cfab-test-config__add" onClick={() => onChange(addTrack(config))}>
        <Plus size={13} /> Add track
      </button>
    </div>
  )
}

// A fresh row needs a name no other row has, or only one of the two would be saved.
function nextValueName(values: ReadonlyArray<[string, string]>): string {
  const names = new Set(values.map(([name]) => name))
  let index = values.length + 1
  while (names.has(`VALUE_${index}`)) index += 1
  return `VALUE_${index}`
}

export default TracksEditor
