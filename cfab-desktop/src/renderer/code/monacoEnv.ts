// The Monaco worker-environment wiring this feature owns (RD d13-code-panels
// R5; grail Theme 6 recs 1 & 4). Import this module ONCE, before the first
// `monaco.editor.create`/`createDiffEditor` call anywhere in the renderer
// (CodeViewer.tsx and DiffViewer.tsx both import it directly, at module
// scope, ahead of their own component bodies) -- Monaco resolves
// `self.MonacoEnvironment.getWorker` lazily, the first time it actually needs
// a worker, but the assignment itself must already be in place by then.
//
// -- The "no language workers in v1" import surface, verified by hand --
// `import * as monaco from 'monaco-editor'` (the bare package specifier)
// resolves to `esm/vs/editor/editor.main.js`, which unconditionally imports
// FOUR heavy `language/{css,html,json,typescript}` contributions -- each of
// which registers its OWN web-worker-based language SERVICE (autocomplete/
// diagnostics), which is exactly the multi-MB-for-no-v1-benefit the RD
// explicitly rules out (a read-only viewer needs no IntelliSense). Verified
// empirically: building with the bare specifier produced separate
// `ts.worker` (12.8 MB!), `json.worker`, `css.worker`, and `html.worker`
// chunks in `out/renderer/assets/` -- confirming the bare import DOES pull
// them in, not merely a theoretical risk.
//
// The fix, also verified by inspecting `node_modules/monaco-editor/esm/vs/`
// directly: `edcore.main.js` is the SAME core-editor-plus-every-browser-
// contribution bundle `editor.main.js` re-exports, MINUS those four heavy
// language services (no worker registration inside it at all) -- diffing
// the two files confirms `edcore.main.js` is a strict subset. Importing it
// here, PLUS every `basic-languages/*/*.contribution.js` (each one is a
// small, LAZILY-loaded, pure-Monarch tokenizer/language-configuration
// module -- no worker, confirmed by their own source: `registerLanguage`
// only calls `languages.registerTokensProviderFactory`/
// `onLanguageEncountered`, both main-thread), reproduces every visible
// editor feature the RD asks for (line numbers, minimap, find widget,
// folding, bracket matching, inferred-language Monarch highlighting for the
// full basic-languages set) with zero language-service workers shipped.
// `monaco.editor.getLanguages()` (CodeViewer's language-tag display) still
// resolves every basic language's registration this way.
//
// This is the ONLY file in this feature that imports the bare `monaco-
// editor` package specifier's side-effecting modules; `CodeViewer.tsx`/
// `DiffViewer.tsx` import the narrower `monaco-editor/esm/vs/editor/
// editor.api` for the `monaco.*` namespace itself (types + the `editor`/
// `languages`/`Uri` values), which does NOT re-trigger `editor.main.js`.
import 'monaco-editor/esm/vs/editor/edcore.main.js'
import 'monaco-editor/esm/vs/basic-languages/abap/abap.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/apex/apex.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/azcli/azcli.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/bat/bat.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/bicep/bicep.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/cameligo/cameligo.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/clojure/clojure.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/coffee/coffee.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/cpp/cpp.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/csharp/csharp.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/csp/csp.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/css/css.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/cypher/cypher.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/dart/dart.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/dockerfile/dockerfile.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/ecl/ecl.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/elixir/elixir.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/flow9/flow9.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/fsharp/fsharp.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/freemarker2/freemarker2.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/go/go.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/graphql/graphql.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/handlebars/handlebars.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/hcl/hcl.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/html/html.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/ini/ini.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/java/java.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/javascript/javascript.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/julia/julia.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/kotlin/kotlin.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/less/less.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/lexon/lexon.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/lua/lua.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/liquid/liquid.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/m3/m3.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/markdown/markdown.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/mdx/mdx.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/mips/mips.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/msdax/msdax.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/mysql/mysql.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/objective-c/objective-c.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/pascal/pascal.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/pascaligo/pascaligo.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/perl/perl.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/pgsql/pgsql.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/php/php.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/pla/pla.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/postiats/postiats.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/powerquery/powerquery.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/powershell/powershell.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/protobuf/protobuf.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/pug/pug.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/python/python.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/qsharp/qsharp.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/r/r.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/razor/razor.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/redis/redis.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/redshift/redshift.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/restructuredtext/restructuredtext.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/ruby/ruby.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/rust/rust.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/sb/sb.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/scala/scala.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/scheme/scheme.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/scss/scss.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/shell/shell.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/solidity/solidity.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/sophia/sophia.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/sparql/sparql.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/sql/sql.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/st/st.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/swift/swift.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/systemverilog/systemverilog.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/tcl/tcl.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/twig/twig.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/typescript/typescript.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/typespec/typespec.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/vb/vb.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/wgsl/wgsl.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/xml/xml.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/yaml/yaml.contribution.js'
import EditorWorker from 'monaco-editor/esm/vs/editor/editor.worker?worker'
// `editor.api.d.ts` itself declares the ambient `self.MonacoEnvironment`
// global (`declare global { var MonacoEnvironment: Environment | undefined }`)
// -- a plain side-effect import brings that declaration file into the
// program (and, at runtime, is a cheap re-export module already implied by
// the contributions above); no separate `declare global` block needed here.
import 'monaco-editor/esm/vs/editor/editor.api.js'

/**
 * Installs `self.MonacoEnvironment.getWorker`, returning the bundled
 * `editor.worker` chunk for every requested label. A plain object
 * (re-)assignment -- calling this more than once (e.g. both CodeViewer AND
 * DiffViewer import this module) is idempotent by construction, and ES
 * module caching means the module body underneath only actually evaluates
 * once per bundle regardless of how many files import it.
 */
function installMonacoEnvironment(): void {
  globalThis.MonacoEnvironment = {
    getWorker: (): Worker => new EditorWorker()
  }
}

installMonacoEnvironment()

export {}
