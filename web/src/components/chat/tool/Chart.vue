<script setup lang="ts">
import { computed } from 'vue'
import type { ChartUIToolInvocation } from '../../../../server/utils/tools/chart'

const props = defineProps<{
  invocation: ChartUIToolInvocation
}>()

const color = computed(() => {
  return ({
    'output-error': 'bg-muted text-error'
  })[props.invocation.state as string] || 'bg-muted text-white'
})

const icon = computed(() => {
  return ({
    'input-available': 'i-lucide-line-chart',
    'output-error': 'i-lucide-triangle-alert'
  })[props.invocation.state as string] || 'i-lucide-loader-circle'
})

const message = computed(() => {
  return ({
    'input-available': 'Generating chart...',
    'output-error': 'Can\'t generate chart, please try again'
  })[props.invocation.state as string] || 'Loading chart data...'
})

const chartWidth = 760
const chartHeight = 280
const padding = { left: 58, right: 20, top: 22, bottom: 48 }

const numericValues = computed(() => {
  if (!props.invocation.output) return []
  return props.invocation.output.data.flatMap(row =>
    props.invocation.output!.series
      .map(series => Number(row[series.key]))
      .filter(Number.isFinite)
  )
})

const yBounds = computed(() => {
  const values = numericValues.value
  if (!values.length) return { min: 0, max: 1 }
  const min = Math.min(0, ...values)
  const max = Math.max(...values)
  return { min, max: max === min ? min + 1 : max }
})

const xAt = (index: number) => {
  const count = props.invocation.output?.data.length ?? 0
  const width = chartWidth - padding.left - padding.right
  return padding.left + (count <= 1 ? width / 2 : index * width / (count - 1))
}

const yAt = (value: unknown) => {
  const number = Number(value)
  const height = chartHeight - padding.top - padding.bottom
  const ratio = (number - yBounds.value.min) / (yBounds.value.max - yBounds.value.min)
  return padding.top + height * (1 - (Number.isFinite(ratio) ? ratio : 0))
}

const seriesPoints = (key: string) => (props.invocation.output?.data ?? [])
  .map((row, index) => `${xAt(index)},${yAt(row[key])}`)
  .join(' ')

const yTicks = computed(() => Array.from({ length: 5 }, (_, index) => {
  const ratio = index / 4
  const value = yBounds.value.max - ratio * (yBounds.value.max - yBounds.value.min)
  return { y: padding.top + ratio * (chartHeight - padding.top - padding.bottom), value }
}))

const xTicks = computed(() => {
  const data = props.invocation.output?.data ?? []
  const count = Math.min(6, data.length)
  if (!count) return []
  const indices = Array.from({ length: count }, (_, index) =>
    Math.round(index * (data.length - 1) / Math.max(1, count - 1))
  )
  return [...new Set(indices)].map(index => ({
    x: xAt(index),
    label: String(data[index]?.[props.invocation.output!.xKey] ?? '')
  }))
})

const formatValue = (value: string | number | undefined): string => {
  if (value === undefined || value === null) return 'N/A'
  if (typeof value === 'string') return value

  if (Number.isInteger(value)) {
    return value.toLocaleString()
  }
  return value.toLocaleString(undefined, {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2
  })
}
</script>

<template>
  <div
    v-if="invocation.state === 'output-available'"
    class="my-5"
  >
    <div
      v-if="invocation.output.title"
      class="flex items-center gap-2 mb-2"
    >
      <UIcon
        name="i-lucide-line-chart"
        class="size-5 text-primary shrink-0"
      />
      <div class="min-w-0">
        <h3 class="text-lg font-semibold truncate">
          {{ invocation.output.title }}
        </h3>
      </div>
    </div>

    <div class="relative overflow-hidden">
      <div class="dot-pattern h-full -top-5 left-0 right-0" />

      <div class="relative rounded-xl border border-default bg-default/70 p-3">
        <div class="mb-2 flex flex-wrap justify-end gap-x-4 gap-y-1">
          <div
            v-for="serie in invocation.output.series"
            :key="serie.key"
            class="flex items-center gap-1.5 text-xs text-muted"
          >
            <span
              class="size-2.5 rounded-full"
              :style="{ backgroundColor: serie.color }"
            />
            {{ serie.name }}
          </div>
        </div>
        <svg
          class="h-[300px] w-full"
          :viewBox="`0 0 ${chartWidth} ${chartHeight}`"
          role="img"
          :aria-label="invocation.output.title || '折线图'"
        >
          <g
            v-for="tick in yTicks"
            :key="tick.y"
          >
            <line
              :x1="padding.left"
              :x2="chartWidth - padding.right"
              :y1="tick.y"
              :y2="tick.y"
              class="chart-grid"
            />
            <text
              :x="padding.left - 8"
              :y="tick.y + 4"
              text-anchor="end"
              class="chart-label"
            >{{ formatValue(tick.value) }}</text>
          </g>
          <text
            v-for="tick in xTicks"
            :key="tick.x"
            :x="tick.x"
            :y="chartHeight - 18"
            text-anchor="middle"
            class="chart-label"
          >{{ tick.label }}</text>
          <polyline
            v-for="serie in invocation.output.series"
            :key="serie.key"
            :points="seriesPoints(serie.key)"
            fill="none"
            :stroke="serie.color"
            stroke-width="3"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
        </svg>
        <div class="flex justify-center text-xs text-muted">
          {{ invocation.output.xLabel }}
        </div>
      </div>
    </div>
  </div>

  <div
    v-else
    class="rounded-xl px-5 py-4 my-5"
    :class="color"
  >
    <div class="flex items-center justify-center h-44">
      <div class="text-center">
        <UIcon
          :name="icon"
          class="size-8 mx-auto mb-2"
          :class="[invocation.state === 'input-streaming' && 'animate-spin']"
        />
        <div class="text-sm">
          {{ message }}
        </div>
      </div>
    </div>
  </div>
</template>

<style>
:root {
  --vis-tooltip-padding: 0 !important;
  --vis-tooltip-background-color: transparent !important;
  --vis-tooltip-border-color: transparent !important;

  --vis-axis-grid-color: rgba(255, 255, 255, 0) !important;
  --vis-axis-tick-label-color: var(--ui-text-muted) !important;
  --vis-axis-label-color: var(--ui-text-toned) !important;
  --vis-legend-label-color: var(--ui-text-muted) !important;

  --dot-pattern-color: #111827;
}

.dark {
  --dot-pattern-color: #9ca3af;
}

.dot-pattern {
  position: absolute;
  background-image: radial-gradient(var(--dot-pattern-color) 1px, transparent 1px);
  background-size: 7px 7px;
  background-position: -8.5px -8.5px;
  opacity: 20%;
  mask-image: radial-gradient(ellipse at center, rgba(0, 0, 0, 1), transparent 75%);
}
</style>
