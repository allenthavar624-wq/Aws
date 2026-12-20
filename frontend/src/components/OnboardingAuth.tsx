import { useState } from 'react'
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  KeyRound,
  Leaf,
  Lock,
  Sparkles,
  TrendingDown,
  UserPlus,
} from 'lucide-react'
import type { AuthConfigResponse } from '../types'

const INTRO_SCREENS = [
  {
    badge: 'Step 1 of 3',
    title: 'Know your electricity bill before it arrives.',
    description:
      'No surprises at the end of the month. Get a clear estimate of what your next bill could look like weeks in advance.',
    icon: Sparkles,
  },
  {
    badge: 'Step 2 of 3',
    title: 'Track your electricity usage and understand what is increasing your bill.',
    description:
      'Compare your meter reading with last month and spot heavy-use appliances like heaters, geysers, and ACs.',
    icon: Leaf,
  },
  {
    badge: 'Step 3 of 3',
    title: 'Get simple suggestions to save electricity every month.',
    description:
      'See how small everyday changes lower your bill—and share electricity costs fairly if you live with flatmates.',
    icon: TrendingDown,
  },
]

interface OnboardingAuthProps {
  authConfig: AuthConfigResponse | null
  authTab: 'login' | 'register' | 'confirm'
  setAuthTab: (tab: 'login' | 'register' | 'confirm') => void
  authEmail: string
  setAuthEmail: (v: string) => void
  authPassword: string
  setAuthPassword: (v: string) => void
  authUsername: string
  setAuthUsername: (v: string) => void
  confirmCode: string
  setConfirmCode: (v: string) => void
  authLoading: boolean
  authError: string | null
  setAuthError: (v: string | null) => void
  authNotice: string | null
  onSubmit: (e: React.FormEvent) => void
}

export function OnboardingAuth({
  authConfig,
  authTab,
  setAuthTab,
  authEmail,
  setAuthEmail,
  authPassword,
  setAuthPassword,
  authUsername,
  setAuthUsername,
  confirmCode,
  setConfirmCode,
  authLoading,
  authError,
  setAuthError,
  authNotice,
  onSubmit,
}: OnboardingAuthProps) {
  const [introIndex, setIntroIndex] = useState(0)
  const activeSlide = INTRO_SCREENS[introIndex]
  const SlideIcon = activeSlide.icon
  const isUnconfigured = authConfig?.provider === 'unconfigured'
  const isCognito = authConfig?.provider === 'cognito'

  return (
    <div className="min-h-screen bg-[#f6f8f6] flex flex-col justify-center px-4 py-8 sm:px-6 lg:px-8">
      <div className="max-w-5xl w-full mx-auto grid grid-cols-1 lg:grid-cols-12 gap-8 items-center">
        {/* Left: Calm Consumer Intro + 3-Screen Onboarding */}
        <div className="lg:col-span-7 space-y-6">
          <div className="inline-flex items-center gap-2.5">
            <div className="h-10 w-10 rounded-2xl bg-green-700 text-white flex items-center justify-center shadow-sm">
              <Leaf className="h-5 w-5" />
            </div>
            <div>
              <span className="text-xl font-bold tracking-tight text-slate-900">BijliGuard</span>
              <span className="block text-xs text-slate-500">Home Electricity Assistant</span>
            </div>
          </div>

          <div className="space-y-3">
            <h1 className="text-3xl sm:text-4xl font-bold tracking-tight text-slate-900 leading-tight">
              Know your electricity bill before it arrives.
            </h1>
            <p className="text-base text-slate-600 max-w-xl leading-relaxed">
              Track your electricity usage, see what your next bill could look like, and find simple ways to save.
            </p>
          </div>

          {/* 3-Screen Quick Onboarding Walkthrough */}
          <div className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-4">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold px-3 py-1 rounded-full bg-green-50 text-green-800">
                {activeSlide.badge}
              </span>
              <div className="flex items-center gap-1.5">
                {INTRO_SCREENS.map((_, idx) => (
                  <button
                    key={idx}
                    type="button"
                    aria-label={`View intro screen ${idx + 1}`}
                    onClick={() => setIntroIndex(idx)}
                    className={`h-2 rounded-full transition-all cursor-pointer ${
                      introIndex === idx ? 'w-6 bg-green-700' : 'w-2 bg-slate-200 hover:bg-slate-300'
                    }`}
                  />
                ))}
              </div>
            </div>

            <div className="flex items-start gap-4">
              <div className="h-11 w-11 shrink-0 rounded-2xl bg-green-50 text-green-700 flex items-center justify-center">
                <SlideIcon className="h-5 w-5" />
              </div>
              <div className="space-y-1.5 min-h-[76px]">
                <h2 className="text-base font-semibold text-slate-900">{activeSlide.title}</h2>
                <p className="text-sm text-slate-600 leading-relaxed">{activeSlide.description}</p>
              </div>
            </div>

            <div className="flex items-center justify-between pt-2 border-t border-slate-100">
              <button
                type="button"
                onClick={() => setIntroIndex((prev) => (prev === 0 ? INTRO_SCREENS.length - 1 : prev - 1))}
                className="inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-800 cursor-pointer py-1 px-2 rounded-lg"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                Back
              </button>
              <button
                type="button"
                onClick={() => setIntroIndex((prev) => (prev + 1) % INTRO_SCREENS.length)}
                className="inline-flex items-center gap-1 text-xs font-semibold text-green-700 hover:text-green-800 cursor-pointer py-1 px-2 rounded-lg hover:bg-green-50"
              >
                {introIndex === INTRO_SCREENS.length - 1 ? 'Start over' : 'Next'}
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          {/* 3-Step Quick Guide */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
            {[
              { num: '1', label: 'Upload your latest bill' },
              { num: '2', label: 'Enter your meter reading' },
              { num: '3', label: 'View your estimated bill' },
            ].map((step) => (
              <div
                key={step.num}
                className="flex items-center gap-2.5 rounded-2xl bg-white/80 border border-slate-200/70 px-3.5 py-2.5"
              >
                <span className="h-6 w-6 shrink-0 rounded-full bg-green-100 text-green-800 font-bold flex items-center justify-center">
                  {step.num}
                </span>
                <span className="font-medium text-slate-700">{step.label}</span>
              </div>
            ))}
          </div>
        </div>

        {/* Right: Clean Sign-In / Registration Card */}
        <div className="lg:col-span-5">
          <div className="rounded-3xl bg-white border border-slate-200/90 p-6 sm:p-7 shadow-sm space-y-5">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h2 className="text-lg font-bold text-slate-900 flex items-center gap-2">
                  <Lock className="h-4 w-4 text-green-700" />
                  {authTab === 'login'
                    ? 'Welcome back'
                    : authTab === 'register'
                    ? 'Create your account'
                    : 'Verify your email'}
                </h2>
                <p className="text-xs text-slate-500 mt-1">
                  Your household readings and bills stay private to your account.
                </p>
              </div>
              {authConfig && (
                <span
                  className={`text-[11px] font-medium px-2.5 py-1 rounded-full shrink-0 ${
                    authConfig.provider === 'cognito'
                      ? 'bg-green-50 text-green-700'
                      : authConfig.provider === 'local_dev'
                      ? 'bg-amber-50 text-amber-800'
                      : 'bg-red-50 text-red-700'
                  }`}
                >
                  {authConfig.provider === 'cognito'
                    ? 'Secured sign-in'
                    : authConfig.provider === 'local_dev'
                    ? 'Local test mode'
                    : 'Sign-in paused'}
                </span>
              )}
            </div>

            {isUnconfigured && (
              <div className="rounded-2xl bg-red-50 border border-red-200/80 p-3.5 text-xs text-red-800 flex items-start gap-2.5">
                <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-red-600" />
                <div>
                  <p className="font-semibold">Local authentication is not enabled yet.</p>
                  <p className="mt-1 text-red-700">
                    Launch the app with <code className="font-mono bg-red-100 px-1 rounded">start.ps1</code> or start
                    the backend with <code className="font-mono bg-red-100 px-1 rounded">LOCAL_AUTH_ENABLED=true</code>.
                  </p>
                </div>
              </div>
            )}

            <div className="grid grid-cols-2 gap-1.5 p-1 rounded-2xl bg-slate-100">
              <button
                type="button"
                onClick={() => {
                  setAuthTab('login')
                  setAuthError(null)
                }}
                className={`py-2 rounded-xl text-xs font-semibold flex items-center justify-center gap-1.5 transition cursor-pointer ${
                  authTab === 'login' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <KeyRound className="h-3.5 w-3.5" />
                Sign In
              </button>
              <button
                type="button"
                onClick={() => {
                  setAuthTab('register')
                  setAuthError(null)
                }}
                className={`py-2 rounded-xl text-xs font-semibold flex items-center justify-center gap-1.5 transition cursor-pointer ${
                  authTab === 'register' || authTab === 'confirm'
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <UserPlus className="h-3.5 w-3.5" />
                Create Account
              </button>
            </div>

            {authNotice && (
              <div className="rounded-2xl bg-green-50 border border-green-200 p-3 text-xs text-green-800 flex items-start gap-2">
                <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5 text-green-700" />
                <span>{authNotice}</span>
              </div>
            )}

            {authError && (
              <div className="rounded-2xl bg-red-50 border border-red-200 p-3 text-xs text-red-700 flex items-start gap-2">
                <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-red-600" />
                <span>{authError}</span>
              </div>
            )}

            <form onSubmit={onSubmit} className="space-y-3.5">
              {authTab === 'register' && authConfig?.provider === 'local_dev' && (
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1.5">Your name (optional)</label>
                  <input
                    type="text"
                    value={authUsername}
                    onChange={(e) => setAuthUsername(e.target.value)}
                    placeholder="e.g. Rohan Sharma"
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-green-600/30 focus:border-green-700"
                  />
                </div>
              )}

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1.5">Email address</label>
                <input
                  type="email"
                  required
                  autoComplete="email"
                  value={authEmail}
                  onChange={(e) => setAuthEmail(e.target.value)}
                  placeholder="you@example.com"
                  className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-green-600/30 focus:border-green-700"
                />
              </div>

              {authTab !== 'confirm' ? (
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1.5">Password</label>
                  <input
                    type="password"
                    required
                    minLength={authTab === 'register' && isCognito ? 10 : 8}
                    autoComplete={authTab === 'register' ? 'new-password' : 'current-password'}
                    value={authPassword}
                    onChange={(e) => setAuthPassword(e.target.value)}
                    placeholder={
                      authTab === 'register' && isCognito
                        ? '10+ chars with upper, lower, number & symbol'
                        : 'At least 8 characters'
                    }
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-green-600/30 focus:border-green-700"
                  />
                  {authTab === 'register' && isCognito && (
                    <p className="mt-1.5 text-[11px] text-slate-500 leading-relaxed">
                      Cognito requires at least 10 characters including uppercase, lowercase, a number, and a symbol
                      (e.g., ! @ # $).
                    </p>
                  )}
                </div>
              ) : (
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1.5">Email verification code</label>
                  <input
                    type="text"
                    required
                    value={confirmCode}
                    onChange={(e) => setConfirmCode(e.target.value)}
                    placeholder="6-digit code from your email"
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-green-600/30 focus:border-green-700"
                  />
                </div>
              )}

              <button
                type="submit"
                disabled={authLoading || isUnconfigured}
                className="w-full py-3 px-4 rounded-xl bg-green-700 hover:bg-green-800 text-white font-semibold text-sm flex items-center justify-center gap-2 transition cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed shadow-sm"
              >
                {authLoading ? (
                  'Please wait...'
                ) : (
                  <>
                    <span>
                      {authTab === 'login'
                        ? 'Sign In'
                        : authTab === 'register'
                        ? 'Register & Sign In'
                        : 'Verify & Sign In'}
                    </span>
                    <ArrowRight className="h-4 w-4" />
                  </>
                )}
              </button>
            </form>
          </div>
        </div>
      </div>
    </div>
  )
}
