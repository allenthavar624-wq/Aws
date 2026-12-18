import type { AuthConfigResponse, AuthSession, AuthUserInfo } from './types'

const SESSION_STORAGE_KEY = 'bijliguard_auth_session'

function decodeJwtPayload(token: string): Record<string, unknown> {
  try {
    const parts = token.split('.')
    if (parts.length !== 3) return {}
    const b64 = parts[1].replace(/-/g, '+').replace(/_/g, '/')
    const padded = b64 + '='.repeat((4 - (b64.length % 4)) % 4)
    return JSON.parse(atob(padded)) as Record<string, unknown>
  } catch {
    return {}
  }
}

export function loadStoredSession(): AuthSession | null {
  try {
    const raw = window.sessionStorage.getItem(SESSION_STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as AuthSession
    if (!parsed?.accessToken || !parsed?.user?.sub) return null
    return parsed
  } catch {
    return null
  }
}

export function saveStoredSession(session: AuthSession | null): void {
  try {
    if (!session) {
      window.sessionStorage.removeItem(SESSION_STORAGE_KEY)
    } else {
      window.sessionStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(session))
    }
  } catch {
    // ignore storage errors in restricted environments
  }
}

async function cognitoPublicCall(
  region: string,
  action: string,
  payload: Record<string, unknown>
): Promise<Record<string, unknown>> {
  const endpoint = `https://cognito-idp.${region}.amazonaws.com/`
  const res = await fetch(endpoint, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/x-amz-json-1.1',
      'X-Amz-Target': `AWSCognitoIdentityProviderService.${action}`,
    },
    body: JSON.stringify(payload),
  })
  const data = (await res.json()) as Record<string, unknown>
  if (!res.ok) {
    const msg =
      (typeof data.message === 'string' && data.message) ||
      (typeof data.__type === 'string' && data.__type.split('#').pop()) ||
      'Amazon Cognito authentication request failed.'
    throw new Error(msg)
  }
  return data
}

function buildCognitoSession(
  authResult: Record<string, unknown>,
  fallbackEmail?: string,
  existingRefreshToken?: string | null
): AuthSession {
  const accessToken = String(authResult.AccessToken || '')
  const idToken = String(authResult.IdToken || '')
  const tokenForClaims = idToken || accessToken
  const claims = decodeJwtPayload(tokenForClaims)
  const accessClaims = decodeJwtPayload(accessToken)
  const exp = Number(accessClaims.exp || claims.exp || Math.floor(Date.now() / 1000) + 1800)
  const groups = Array.isArray(accessClaims['cognito:groups'])
    ? (accessClaims['cognito:groups'] as unknown[]).map(String)
    : Array.isArray(claims['cognito:groups'])
    ? (claims['cognito:groups'] as unknown[]).map(String)
    : []
  const roles = groups.includes('admins') || groups.includes('admin') ? ['member', 'admin'] : ['member']
  const user: AuthUserInfo = {
    sub: String(accessClaims.sub || claims.sub || ''),
    email: typeof claims.email === 'string' ? claims.email : fallbackEmail ?? null,
    username:
      (typeof claims['cognito:username'] === 'string' && claims['cognito:username']) ||
      (typeof accessClaims.username === 'string' && accessClaims.username) ||
      fallbackEmail ||
      null,
    roles,
  }
  return {
    // Pass Cognito AccessToken as Bearer token (ID claims extracted above for UI display only)
    accessToken,
    refreshToken: typeof authResult.RefreshToken === 'string' ? authResult.RefreshToken : existingRefreshToken ?? null,
    expiresAt: exp,
    provider: 'cognito',
    user,
  }
}

export async function loginWithConfig(
  apiBase: string,
  cfg: AuthConfigResponse,
  email: string,
  password: string
): Promise<AuthSession> {
  if (cfg.provider === 'cognito' && cfg.cognito?.client_id && cfg.cognito?.region) {
    const res = await cognitoPublicCall(cfg.cognito.region, 'InitiateAuth', {
      AuthFlow: 'USER_PASSWORD_AUTH',
      ClientId: cfg.cognito.client_id,
      AuthParameters: {
        USERNAME: email.trim(),
        PASSWORD: password,
      },
    })
    const authResult = (res.AuthenticationResult || {}) as Record<string, unknown>
    if (!authResult.AccessToken) {
      throw new Error('Additional Cognito authentication challenge required before sign-in.')
    }
    const session = buildCognitoSession(authResult, email.trim())
    saveStoredSession(session)
    return session
  }

  const res = await fetch(`${apiBase}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email: email.trim(), password }),
  })
  const data = (await res.json()) as Record<string, unknown>
  if (!res.ok) {
    throw new Error(typeof data.detail === 'string' ? data.detail : 'Sign in failed.')
  }
  const session: AuthSession = {
    accessToken: String(data.access_token),
    refreshToken: typeof data.refresh_token === 'string' ? data.refresh_token : null,
    expiresAt: Number(data.expires_at || Math.floor(Date.now() / 1000) + 1800),
    provider: 'local_dev',
    user: data.user as AuthUserInfo,
  }
  saveStoredSession(session)
  return session
}

export async function registerWithConfig(
  apiBase: string,
  cfg: AuthConfigResponse,
  email: string,
  password: string,
  username?: string
): Promise<{ session: AuthSession | null; needsConfirmation: boolean; message?: string }> {
  if (cfg.provider === 'cognito' && cfg.cognito?.client_id && cfg.cognito?.region) {
    const data = await cognitoPublicCall(cfg.cognito.region, 'SignUp', {
      ClientId: cfg.cognito.client_id,
      Username: email.trim(),
      Password: password,
      UserAttributes: [{ Name: 'email', Value: email.trim() }],
    })
    if (data.UserConfirmed === true) {
      const session = await loginWithConfig(apiBase, cfg, email, password)
      return { session, needsConfirmation: false }
    }
    return {
      session: null,
      needsConfirmation: true,
      message: 'Account created in Amazon Cognito. Enter the email verification code to confirm and sign in.',
    }
  }

  const res = await fetch(`${apiBase}/api/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      email: email.trim(),
      password,
      username: username?.trim() || undefined,
    }),
  })
  const data = (await res.json()) as Record<string, unknown>
  if (!res.ok) {
    const msg =
      typeof data.detail === 'string'
        ? data.detail
        : Array.isArray(data.detail) && typeof (data.detail[0] as { msg?: unknown })?.msg === 'string'
        ? String((data.detail[0] as { msg: string }).msg).replace(/^Value error,\s*/i, '')
        : 'Registration failed.'
    throw new Error(msg)
  }
  const session: AuthSession = {
    accessToken: String(data.access_token),
    refreshToken: typeof data.refresh_token === 'string' ? data.refresh_token : null,
    expiresAt: Number(data.expires_at || Math.floor(Date.now() / 1000) + 1800),
    provider: 'local_dev',
    user: data.user as AuthUserInfo,
  }
  saveStoredSession(session)
  return { session, needsConfirmation: false }
}

export async function confirmCognitoRegistration(
  cfg: AuthConfigResponse,
  email: string,
  confirmationCode: string
): Promise<void> {
  if (!cfg.cognito?.client_id || !cfg.cognito?.region) {
    throw new Error('Amazon Cognito configuration missing.')
  }
  await cognitoPublicCall(cfg.cognito.region, 'ConfirmSignUp', {
    ClientId: cfg.cognito.client_id,
    Username: email.trim(),
    ConfirmationCode: confirmationCode.trim(),
  })
}

export async function refreshAuthSession(
  apiBase: string,
  cfg: AuthConfigResponse | null,
  current: AuthSession
): Promise<AuthSession | null> {
  if (!current.refreshToken) return null
  try {
    if (current.provider === 'cognito' && cfg?.cognito?.client_id && cfg?.cognito?.region) {
      const res = await cognitoPublicCall(cfg.cognito.region, 'InitiateAuth', {
        AuthFlow: 'REFRESH_TOKEN_AUTH',
        ClientId: cfg.cognito.client_id,
        AuthParameters: { REFRESH_TOKEN: current.refreshToken },
      })
      const authResult = (res.AuthenticationResult || {}) as Record<string, unknown>
      if (!authResult.AccessToken) return null
      const refreshed = buildCognitoSession(authResult, current.user.email ?? undefined, current.refreshToken)
      saveStoredSession(refreshed)
      return refreshed
    }

    const res = await fetch(`${apiBase}/api/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: current.refreshToken }),
    })
    if (!res.ok) return null
    const data = (await res.json()) as Record<string, unknown>
    const refreshed: AuthSession = {
      accessToken: String(data.access_token),
      refreshToken: typeof data.refresh_token === 'string' ? data.refresh_token : current.refreshToken,
      expiresAt: Number(data.expires_at || Math.floor(Date.now() / 1000) + 1800),
      provider: 'local_dev',
      user: data.user as AuthUserInfo,
    }
    saveStoredSession(refreshed)
    return refreshed
  } catch {
    return null
  }
}

export async function logoutAuthSession(apiBase: string, session: AuthSession | null): Promise<void> {
  if (session?.accessToken && session.provider === 'local_dev') {
    try {
      await fetch(`${apiBase}/api/auth/logout`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${session.accessToken}`,
        },
        body: JSON.stringify({ refresh_token: session.refreshToken }),
      })
    } catch {
      // always clear local session even on network failure
    }
  }
  saveStoredSession(null)
}
