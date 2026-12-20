ADJECTIVES = (
    "(?:active|available|checked|closed|collapsed|complete|completed|dirty|disabled|done|empty|enabled|expanded"
    "|hidden|loading|locked|open|optional|pending|readonly|ready|required|selected|valid|verified|visible"
    "|approved|archived|blocked|cancelled|deleted|muted|paid|published|reported|seen|sent)"
)
FLUENT = (
    r"\bexpect\(|\bMockery::|\bRoute::|::factory\(|->(?:shouldReceive|shouldNotReceive|shouldHaveReceived|expects|allows|andReturn\w*"
    r"|andThrow|once|twice|times|never|with\w*|and|each|to[A-Z]\w*|where\w*|orWhere\w*|select|orderBy\w*|latest|oldest"
    r"|limit|take|skip|groupBy|having|join|leftJoin|pluck|first\w*|exists|count|paginate|get|name|middleware|prefix|group"
    r"|all|toArray|values|keys|map|filter|reject|sum|isEmpty|isNotEmpty|contains|unique|sortBy\w*|flatten|implode)\("
)
MODEL = r"\bclass\s+\w+\s+extends\s+\\?(?:[\w\\]*\\)?(?:Model|Authenticatable|Pivot|MorphPivot)\b"
