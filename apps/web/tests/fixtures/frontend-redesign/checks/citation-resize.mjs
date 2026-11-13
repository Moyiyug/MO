import citations from './citation-return.mjs'
export default async function resize(page,context) { page.__frontendAcceptance.citationReturnWidth=768;return citations(page,context) }
