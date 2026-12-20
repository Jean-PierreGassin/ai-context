ADJECTIVES = (
    "(?:active|available|checked|closed|collapsed|complete|completed|dirty|disabled|done|empty|enabled|expanded"
    "|hidden|loading|locked|open|optional|pending|readonly|ready|required|selected|valid|verified|visible)"
)
FLUENT = (
    r"\bexpect\(|\bMockery::|\bRoute::|->(?:shouldReceive|shouldNotReceive|shouldHaveReceived|expects|allows|andReturn\w*"
    r"|andThrow|once|twice|times|never|with\w*|and|each|to[A-Z]\w*|where\w*|orWhere\w*|select|orderBy\w*|latest|oldest"
    r"|limit|take|skip|groupBy|having|join|leftJoin|pluck|first\w*|exists|count|paginate|get|name|middleware|prefix|group)\("
)
MODEL = r"\bclass\s+\w+\s+extends\s+\\?(?:[\w\\]*\\)?(?:Model|Authenticatable|Pivot|MorphPivot)\b"
