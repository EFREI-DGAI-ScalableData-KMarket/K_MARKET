from graphql import GraphQLError


def gql_error(code: str, message: str, **details) -> GraphQLError:
    extensions = {"code": code}
    if details:
        extensions["details"] = details
    return GraphQLError(message, extensions=extensions)
