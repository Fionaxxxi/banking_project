import { defineHandler, HTTPError } from 'nitro'

export default defineHandler(() => {
  throw new HTTPError({ statusCode: 409, statusMessage: 'Upload an original to the enterprise library and add it through a verified answer. Free text cannot become an indexed source.' })
})
