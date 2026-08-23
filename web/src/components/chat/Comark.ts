import { defineComarkComponent } from '@comark/vue'
import SourceLink from './SourceLink.vue'
import CiteMark from './CiteMark.vue'

export default defineComarkComponent({
  name: 'ChatComark',
  components: {
    'source-link': SourceLink,
    'cite-mark': CiteMark,
  },
  class: 'markdown-body comark-content *:first:mt-0 *:last:mb-0'
})

