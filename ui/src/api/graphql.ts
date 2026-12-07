import { refresh, sessionExpired } from '../auth/auth';
import { ApiError, http } from './http';

type GraphQLError = { message: string; extensions?: { code?: string; details?: unknown } };
type GraphQLResponse<T> = { data?: T; errors?: GraphQLError[] };

const STATUS_BY_CODE: Record<string, number> = {
  UNAUTHORIZED: 401,
  FORBIDDEN: 403,
  NOT_FOUND: 404,
  VALIDATION_ERROR: 400,
  CONFLICT: 409,
  UPSTREAM_ERROR: 502,
};

const isUnauthorized = (body: GraphQLResponse<unknown>) => body.errors?.[0]?.extensions?.code === 'UNAUTHORIZED';

// Le serveur répond 200 même en erreur (code dans errors[].extensions.code) : un jeton expiré arrive en 200 + UNAUTHORIZED.
export async function gql<T>(endpoint: string, query: string, variables?: Record<string, unknown>): Promise<T> {
  const post = () =>
    http<GraphQLResponse<T>>(endpoint, {
      method: 'POST',
      body: JSON.stringify({ query, variables }),
    });

  let body = await post();
  if (isUnauthorized(body)) {
    if (await refresh()) body = await post();
    if (isUnauthorized(body)) sessionExpired();
  }

  const err = body.errors?.[0];
  if (err) {
    const code = err.extensions?.code ?? 'GRAPHQL_ERROR';
    const status = STATUS_BY_CODE[code] ?? 500;
    const message = status === 403 ? "Votre rôle ne permet pas cette action." : err.message;
    throw new ApiError(status, code, message, err.extensions?.details);
  }
  return body.data as T;
}