// Private byte storage. Only the server knows the bearer token. No public HTML routes.
const headers = {"Cache-Control":"no-store", "X-Content-Type-Options":"nosniff"}
const status = code => new Response(null, {status:code,headers})

export default {
  async fetch(request, env) {
    const auth = request.headers.get("Authorization")
    if (!auth?.startsWith("Bearer ") || !env.TOKEN_HASH) return status(401)
    const raw = new TextEncoder().encode(auth.slice(7))
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", raw))
    const hex = Array.from(digest, c=>c.toString(16).padStart(2,"0")).join("")
    if (hex !== env.TOKEN_HASH) return status(403)
    const {pathname} = new URL(request.url)
    if (pathname === "/v1/embed" && request.method === "POST") {
      const size=Number(request.headers.get("Content-Length"))
      if (!size || size > 65536) return status(413)
      const input=await request.json()
      if (!Array.isArray(input) || !input.length || input.length>32 ||
          input.some(t=>typeof t!=="string" || t.length>768)) return status(400)
      const result=await env.AI.run("@cf/baai/bge-small-en-v1.5",{text:input})
      return Response.json(result.data,{headers})
    }
    if (!/^\/v1\/(page|design|index)\/[a-f0-9]{32}(\/[a-f0-9]{64}\/\d{1,2})?$/.test(pathname)) return status(404)
    const key = pathname.slice(1)
    if (request.method === "PUT") {
      const size = Number(request.headers.get("Content-Length"))
      if (!size || size > 16 * 1024 * 1024 || !request.body) return status(413)
      await env.CACHE.put(key,request.body,{expirationTtl:7*86400})
      return status(204)
    }
    if (request.method !== "GET") return status(405)
    const value = await env.CACHE.get(key,"stream")
    if (value === null) return status(404)
    return new Response(value,{headers:{...headers,"Content-Type":"application/octet-stream"}})
  }
}
