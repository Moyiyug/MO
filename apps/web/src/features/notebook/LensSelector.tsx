import { useId, type KeyboardEvent } from 'react'

import type { Lens } from '@/types/learningPreferences'

import { LENS_OPTIONS } from './lens'

export function LensSelector({
  value,
  onChange,
  disabled = false,
  name = 'lens',
  label = '关注视角',
  error,
  onDismiss,
  variant = 'chips',
}: {
  value: Lens | null
  onChange: (lens: Lens) => void
  disabled?: boolean
  name?: string
  label?: string
  error?: string | null
  /** Escape returns focus to the control that opened this selector. */
  onDismiss?: () => void
  /** 'list' renders a full-width M3 radio list (settings rows). */
  variant?: 'chips' | 'list'
}) {
  const autoId = useId()
  const errorId = `${autoId}-error`

  function focusValue(next: Lens) {
    document.getElementById(`${autoId}-${next}`)?.focus()
  }

  function onKeyDown(event: KeyboardEvent<HTMLFieldSetElement>) {
    if (event.key === 'Escape') {
      event.preventDefault()
      onDismiss?.()
      return
    }
    if (disabled || value == null) return
    const index = LENS_OPTIONS.findIndex((option) => option.value === value)
    const nextIndex = event.key === 'ArrowRight' || event.key === 'ArrowDown'
      ? (index + 1) % LENS_OPTIONS.length
      : event.key === 'ArrowLeft' || event.key === 'ArrowUp'
        ? (index - 1 + LENS_OPTIONS.length) % LENS_OPTIONS.length
        : event.key === 'Home'
          ? 0
          : event.key === 'End'
            ? LENS_OPTIONS.length - 1
            : null
    if (nextIndex == null) return
    event.preventDefault()
    const next = LENS_OPTIONS[nextIndex].value
    if (next !== value) onChange(next)
    focusValue(next)
  }

  return (
    <div className="m3-lens-wrap">
      <fieldset
        className={variant === 'list' ? 'm3-lens m3-lens--list' : 'm3-lens'}
        style={variant === 'list' ? undefined : { display: 'flex', flexWrap: 'wrap', maxWidth: '100%' }}
        role="radiogroup"
        aria-label={label}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errorId : undefined}
        disabled={disabled}
        onKeyDown={onKeyDown}
      >
        {LENS_OPTIONS.map((option) => {
          const descId = `${autoId}-${option.value}-desc`
          return (
            <label key={option.value} className="m3-lens-option">
              <input
                id={`${autoId}-${option.value}`}
                type="radio"
                name={name}
                value={option.value}
                checked={value === option.value}
                disabled={disabled}
                aria-label={option.label}
                aria-describedby={descId}
                onChange={() => {
                  if (!disabled && value !== option.value) onChange(option.value)
                }}
              />
              <span>{option.label}</span>
              <small id={descId}>{option.description}</small>
            </label>
          )
        })}
      </fieldset>
      {error ? (
        <p id={errorId} className="m3-lens-error" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  )
}
