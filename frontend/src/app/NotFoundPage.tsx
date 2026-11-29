import { Link } from 'react-router'

export function NotFoundPage() {
  return (
    <section className="mx-auto max-w-xl px-4 py-16 text-center">
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <p className="mt-2 text-slate-600">The page you requested does not exist.</p>
      <Link className="mt-6 inline-block text-indigo-600 hover:underline" to="/">
        Go to home
      </Link>
    </section>
  )
}
