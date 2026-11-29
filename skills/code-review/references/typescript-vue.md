# TypeScript, JavaScript, Vue/Nuxt and React: failure shapes worth checking

Each bullet is a shape to look for, usually with the case where it is fine. They are
candidates under the skill's own rules: read the code before reporting one, and skip
what ESLint, `tsc` or `vue-tsc` already enforce unless the code shows a consequence
those tools don't express.

Written for this skill; not taken from an upstream.

## Types That Promise More Than the Runtime Delivers
- `as` casts, non-null `!`, or `any` on data that crosses a boundary (a request body, `JSON.parse`, `localStorage`, a third-party response). The type says validated; nothing validated it. Fine when a schema (zod, valibot) parsed the value first.
- `!` or optional chaining used to silence a null the code can really reach. Trace where the value comes from before deciding which it is.
- A `switch` or `if` chain over a union with no exhaustiveness check, where a newly added member falls through silently.
- `||` used for a default where `0`, `''` or `false` are valid values; `??` is the fix. Don't flag it where falsy really means absent.
- An object typed by assertion to a wider shape and then spread into a database write or API call, carrying fields the type hides.

## Async
- A promise neither awaited, returned nor caught, in a path whose failure matters. Fire-and-forget is fine when it is deliberate and has its own error handling.
- `await` inside `forEach` or `map` without `Promise.all`: the loop finishes before the work does, and errors escape the surrounding `try`.
- Independent requests awaited one after another on a hot path. Don't flag sequential awaits that depend on each other or that deliberately limit concurrency.
- `Promise.all` where one rejection abandons work that has side effects, with nothing cleaning up the rest.
- State written after an `await` without checking that the component is still mounted, the request is still the latest, or the value was not changed meanwhile (out-of-order responses in search-as-you-type).

## Values and Mutation
- `sort()`, `reverse()` or `splice()` on an array that is a prop, a store value or a cached result: they mutate in place.
- `sort()` without a comparator on numbers, or string comparison of dates and versions.
- Money or quantities in floating point compared with `===` or summed without rounding.
- `Date` built from a date-only string or formatted without a time zone, where server and browser can disagree about the day.
- Deep structures copied with spread and then mutated one level down.

## Vue and Nuxt
- Reactivity lost by destructuring a `reactive()` object or a Pinia store (use `toRefs`/`storeToRefs`), or by passing `foo.value` where the ref itself was needed. Props destructuring is reactive only from Vue 3.5.
- A prop mutated in the child, including pushing into a prop array.
- `v-for` keyed by index, or not keyed, over a list that reorders or deletes and whose children hold state or inputs.
- A `computed` with side effects, or a `watch` that only derives a value a `computed` would give.
- `watch` on a plain value or a non-reactive getter, which never fires.
- **Module-level state on the server.** A `ref`, `reactive` or plain object at the top of a composable or util is shared by every request under SSR, so one user's data can reach another's response. `useState` or a store is the per-request form.
- `$fetch` called directly in `setup` during SSR, which runs once on the server and again on the client. `useFetch`/`useAsyncData` transfer the result.
- A composable that needs the Nuxt instance called after an `await` in middleware, a plugin or a plain async function.
- Secrets under `runtimeConfig.public`, or read on the client from `process.env`.
- Server routes (`server/api`, `server/routes`): a body or query used without validation, a handler that lacks the auth check its siblings have, an ID from the URL used without checking it belongs to the caller.
- Event listeners, intervals or subscriptions added in `onMounted` with no matching cleanup.

## React and Next
- A stale closure: an effect, callback or timer reading state or props it does not list as dependencies.
- An effect that sets state derived from other state or props, where computing it during render is simpler and avoids the extra pass.
- An effect with no cleanup for the subscription, timer or request it starts.
- `setState(value + 1)` where several updates batch and the functional form is required.
- A component defined inside another component, remounting and losing state on every render.
- Server-only values or secrets imported into a client component; a `NEXT_PUBLIC_` variable holding a secret.
- A server action or route handler that trusts its arguments because the form that calls it was validated.

## Node and Server Code
- An error caught and replaced by a default, an empty array or a success response on a path where the caller needs to know.
- A path built from user input without normalising and checking it stays under the intended root.
- `child_process.exec` or a shell string built from input; the argument-array forms avoid the shell.
- `eval`, `new Function`, or a `RegExp` built from user input (injection in the first two, catastrophic backtracking in the third).
- `innerHTML`, `v-html` or `dangerouslySetInnerHTML` fed with content that was not sanitised for HTML.
- An outbound request to a URL the user supplies, with no restriction on host or scheme.
