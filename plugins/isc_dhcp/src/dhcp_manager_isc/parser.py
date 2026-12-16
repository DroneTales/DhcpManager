"""A small syntax-aware reader and writer for the supported dhcpd.conf subset.

The parser understands the ordinary declarations managed by the UI: options,
lease timers, subnets, ranges, pools and host reservations. Statements it
does not understand are retained verbatim and written back unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass

from dhcp_manager.backends.models import (
    DhcpConfig,
    IpRange,
    Pool,
    Reservation,
    ScopeOptions,
    Subnet,
)


class ConfigParseError(ValueError):
    def __init__(self, message: str, line: int | None = None) -> None:
        self.line = line
        prefix = f"Строка {line}: " if line else ""
        super().__init__(prefix + message)


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    start: int
    end: int
    line: int


@dataclass
class Statement:
    header: list[Token]
    body: list[Statement] | None
    raw: str
    line: int

    @property
    def words(self) -> list[str]:
        return [token.value for token in self.header if token.kind in ("word", "string")]


@dataclass
class _Lexed:
    tokens: list[Token]
    comments: list[str]


def _lex(text: str) -> _Lexed:
    tokens: list[Token] = []
    comments: list[str] = []
    i = 0
    line = 1
    length = len(text)
    while i < length:
        ch = text[i]
        if ch in " \t\r\n":
            if ch == "\n":
                line += 1
            i += 1
            continue
        if ch == "#":
            end = text.find("\n", i)
            if end == -1:
                end = length
            comments.append(text[i:end].rstrip())
            i = end
            continue
        if ch in "{};,":
            kind = {"{": "lbrace", "}": "rbrace", ";": "semicolon", ",": "comma"}[ch]
            tokens.append(Token(kind, ch, i, i + 1, line))
            i += 1
            continue
        if ch == '"':
            start = i
            i += 1
            out: list[str] = []
            while i < length and text[i] != '"':
                if text[i] == "\\" and i + 1 < length:
                    i += 1
                    out.append(text[i])
                    if text[i] == "\n":
                        line += 1
                else:
                    if text[i] == "\n":
                        line += 1
                    out.append(text[i])
                i += 1
            if i >= length:
                raise ConfigParseError("незакрытая строка в кавычках", line)
            i += 1
            tokens.append(Token("string", "".join(out), start, i, line))
            continue
        start = i
        while i < length and text[i] not in ' \t\r\n{};,"#':
            i += 1
        tokens.append(Token("word", text[start:i], start, i, line))
    return _Lexed(tokens=tokens, comments=comments)


class _Parser:
    def __init__(self, tokens: list[Token], text: str) -> None:
        self.tokens = tokens
        self.text = text
        self.pos = 0

    def parse(self) -> list[Statement]:
        statements = self._statements()
        if self.pos != len(self.tokens):
            token = self.tokens[self.pos]
            raise ConfigParseError("лишняя закрывающая скобка", token.line)
        return statements

    def _statements(self) -> list[Statement]:
        statements: list[Statement] = []
        while self.pos < len(self.tokens):
            token = self.tokens[self.pos]
            if token.kind == "rbrace":
                break
            header: list[Token] = []
            while self.pos < len(self.tokens):
                token = self.tokens[self.pos]
                if token.kind in ("semicolon", "lbrace", "rbrace"):
                    break
                header.append(token)
                self.pos += 1
            if self.pos >= len(self.tokens):
                if header:
                    raise ConfigParseError("незавершённое выражение", header[0].line)
                break
            token = self.tokens[self.pos]
            if token.kind == "rbrace":
                if header:
                    raise ConfigParseError("пропущена точка с запятой", header[0].line)
                break
            if not header:
                raise ConfigParseError("пустое выражение", token.line)
            start = header[0].start
            if token.kind == "semicolon":
                self.pos += 1
                statements.append(
                    Statement(header, None, self.text[start:token.end].strip(), header[0].line)
                )
                continue
            # Left brace.
            self.pos += 1
            body = self._statements()
            if self.pos >= len(self.tokens) or self.tokens[self.pos].kind != "rbrace":
                raise ConfigParseError("не закрыта фигурная скобка", token.line)
            closing = self.tokens[self.pos]
            self.pos += 1
            end = closing.end
            # A trailing semicolon after a block is accepted by dhcpd.
            if self.pos < len(self.tokens) and self.tokens[self.pos].kind == "semicolon":
                end = self.tokens[self.pos].end
                self.pos += 1
            statements.append(
                Statement(header, body, self.text[start:end].strip(), header[0].line)
            )
        return statements


def _as_int(token: Token) -> int:
    try:
        return int(token.value, 10)
    except ValueError as exc:
        raise ConfigParseError("ожидалось целое число", token.line) from exc


def _quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _groups(tokens: list[Token]) -> list[list[Token]]:
    groups: list[list[Token]] = []
    current: list[Token] = []
    for token in tokens:
        if token.kind == "comma":
            groups.append(current)
            current = []
        else:
            current.append(token)
    groups.append(current)
    if any(not group for group in groups):
        bad = next(token for token in tokens if token.kind == "comma")
        raise ConfigParseError("пустое значение в списке", bad.line)
    return groups


def _single_text(group: list[Token], line: int) -> str:
    if len(group) != 1 or group[0].kind not in ("word", "string"):
        raise ConfigParseError("ожидалось одно значение", line)
    return group[0].value


_STRING_OPTIONS = {"domain-name": "domain_name"}
_STRING_LIST_OPTIONS = {"domain-search": "domain_search"}
_IP_LIST_OPTIONS = {
    "domain-name-servers": "dns_servers",
    "routers": "routers",
    "ntp-servers": "ntp_servers",
}
_IP_OPTIONS = {"subnet-mask": "subnet_mask", "broadcast-address": "broadcast_address"}


def _apply_option(tokens: list[Token], options: ScopeOptions) -> bool:
    """Parse a known option statement. Unknown options return False."""
    if len(tokens) < 3 or tokens[0].kind != "word" or tokens[0].value != "option":
        return False
    name_token = tokens[1]
    if name_token.kind != "word":
        return False
    name = name_token.value.lower()
    known = (
        name in _STRING_OPTIONS
        or name in _STRING_LIST_OPTIONS
        or name in _IP_LIST_OPTIONS
        or name in _IP_OPTIONS
    )
    if not known:
        return False
    groups = _groups(tokens[2:])
    line = name_token.line
    if name in _STRING_OPTIONS:
        value = _single_text(groups[0], line) if len(groups) == 1 else ""
        if not value and len(tokens[2:]) != 1:
            raise ConfigParseError(f"неверное значение option {name}", line)
        setattr(options, _STRING_OPTIONS[name], _single_text(groups[0], line))
        return True
    if name in _STRING_LIST_OPTIONS:
        setattr(options, _STRING_LIST_OPTIONS[name], [_single_text(g, line) for g in groups])
        return True
    if name in _IP_LIST_OPTIONS:
        setattr(options, _IP_LIST_OPTIONS[name], [_single_text(g, line) for g in groups])
        return True
    setattr(options, _IP_OPTIONS[name], _single_text(groups[0], line))
    return True


def _apply_scope_simple(statement: Statement, options: ScopeOptions) -> bool:
    words = statement.words
    if not words:
        return False
    if words[0] == "option":
        return _apply_option(statement.header, options)
    if words[0] == "default-lease-time" and len(statement.header) == 2:
        options.default_lease_time = _as_int(statement.header[1])
        return True
    if words[0] == "max-lease-time" and len(statement.header) == 2:
        options.max_lease_time = _as_int(statement.header[1])
        return True
    return False


def _parse_range(statement: Statement) -> IpRange:
    words = statement.words
    if len(words) == 3 and words[0] == "range":
        return IpRange(start=words[1], end=words[2])
    if len(words) == 2 and words[0] == "range":
        return IpRange(start=words[1], end=words[1])
    raise ConfigParseError("неподдерживаемая форма range", statement.line)


def _parse_host(statement: Statement) -> Reservation:
    words = statement.words
    if len(words) != 2 or words[0] != "host":
        raise ConfigParseError("неверное объявление host", statement.line)
    mac = ""
    ip = ""
    options = ScopeOptions()
    extras: list[str] = []
    for child in statement.body or []:
        cwords = child.words
        if not cwords:
            extras.append(child.raw)
            continue
        if cwords[0] == "hardware" and len(cwords) == 3 and cwords[1] == "ethernet":
            mac = cwords[2]
        elif cwords[0] == "fixed-address" and len(cwords) == 2:
            ip = cwords[1]
        elif _apply_scope_simple(child, options):
            continue
        else:
            extras.append(child.raw)
    return Reservation(
        name=words[1], mac=mac, ip=ip, options=options, extras=extras
    )


def _parse_pool(statement: Statement, *, implicit: bool = False) -> Pool:
    pool = Pool(implicit=implicit, options=ScopeOptions())
    for child in statement.body or []:
        cwords = child.words
        if not cwords:
            pool.extras.append(child.raw)
            continue
        if cwords[0] == "range" and not implicit:
            pool.ranges.append(_parse_range(child))
        elif _apply_scope_simple(child, pool.options):
            continue
        else:
            pool.extras.append(child.raw)
    return pool


def _parse_subnet(statement: Statement) -> tuple[Subnet, list[Reservation]]:
    words = statement.words
    if len(words) != 4 or words[0] != "subnet" or words[2] != "netmask":
        raise ConfigParseError("неверное объявление subnet", statement.line)
    subnet = Subnet(network=words[1], netmask=words[3], options=ScopeOptions())
    direct_ranges: list[IpRange] = []
    reservations: list[Reservation] = []
    for child in statement.body or []:
        cwords = child.words
        if not cwords:
            subnet.extras.append(child.raw)
            continue
        if cwords[0] == "range":
            direct_ranges.append(_parse_range(child))
        elif cwords[0] == "pool" and len(cwords) == 1 and child.body is not None:
            subnet.pools.append(_parse_pool(child))
        elif cwords[0] == "host" and child.body is not None:
            reservations.append(_parse_host(child))
        elif _apply_scope_simple(child, subnet.options):
            continue
        else:
            subnet.extras.append(child.raw)
    if direct_ranges:
        subnet.pools.insert(0, Pool(ranges=direct_ranges, implicit=True))
    return subnet, reservations


def parse_config(text: str) -> DhcpConfig:
    lexed = _lex(text)
    statements = _Parser(lexed.tokens, text).parse()
    config = DhcpConfig(comments=lexed.comments)
    for statement in statements:
        words = statement.words
        if not words:
            config.extras.append(statement.raw)
            continue
        head = words[0]
        if statement.body is None:
            if head == "authoritative" and len(words) == 1:
                config.authoritative = True
                continue
            if words[:2] == ["not", "authoritative"] and len(words) == 2:
                config.authoritative = False
                continue
            if head == "next-server" and len(words) == 2:
                config.next_server = words[1]
                continue
            if head == "filename" and len(words) == 2:
                config.boot_file = words[1]
                continue
            if _apply_scope_simple(statement, config.server_options):
                continue
            config.extras.append(statement.raw)
        elif head == "subnet":
            subnet, nested_hosts = _parse_subnet(statement)
            config.subnets.append(subnet)
            config.reservations.extend(nested_hosts)
        elif head == "host":
            config.reservations.append(_parse_host(statement))
        else:
            # shared-network, group, class and any other advanced construct
            # are kept verbatim until a backend-specific editor exists.
            config.extras.append(statement.raw)
    return config


def _render_extras(extras: list[str], indent: str) -> list[str]:
    result: list[str] = []
    for raw in extras:
        for line in raw.splitlines() or [raw]:
            result.append((indent + line).rstrip())
    return result


def _render_options(options: ScopeOptions, indent: str, *, server: bool = False) -> list[str]:
    lines: list[str] = []

    def option(name: str, value: str) -> None:
        lines.append(f"{indent}option {name} {value};")

    if options.domain_name:
        option("domain-name", _quote(options.domain_name))
    if options.domain_search:
        option("domain-search", ", ".join(_quote(v) for v in options.domain_search))
    if options.subnet_mask:
        option("subnet-mask", options.subnet_mask)
    if options.broadcast_address:
        option("broadcast-address", options.broadcast_address)
    if options.routers:
        option("routers", ", ".join(options.routers))
    if options.dns_servers:
        option("domain-name-servers", ", ".join(options.dns_servers))
    if options.ntp_servers:
        option("ntp-servers", ", ".join(options.ntp_servers))
    if options.default_lease_time is not None:
        lines.append(f"{indent}default-lease-time {options.default_lease_time};")
    if options.max_lease_time is not None:
        lines.append(f"{indent}max-lease-time {options.max_lease_time};")
    lines.extend(_render_extras(options.extras, indent))
    return lines


def _render_pool(pool: Pool, indent: str) -> list[str]:
    lines: list[str] = []
    if pool.implicit:
        for ip_range in pool.ranges:
            lines.append(f"{indent}range {ip_range.start} {ip_range.end};")
        # Implicit range statements live directly in the subnet. Any options
        # belong to the subnet itself, not to this synthetic pool.
        lines.extend(_render_extras(pool.extras, indent))
        return lines
    lines.append(f"{indent}pool {{")
    inner = indent + "    "
    for ip_range in pool.ranges:
        lines.append(f"{inner}range {ip_range.start} {ip_range.end};")
    lines.extend(_render_options(pool.options, inner))
    lines.extend(_render_extras(pool.extras, inner))
    lines.append(f"{indent}}}")
    return lines


def _render_subnet(subnet: Subnet) -> list[str]:
    lines = [f"subnet {subnet.network} netmask {subnet.netmask} {{"]
    indent = "    "
    lines.extend(_render_options(subnet.options, indent))
    for pool in subnet.pools:
        lines.extend(_render_pool(pool, indent))
    lines.extend(_render_extras(subnet.extras, indent))
    lines.append("}")
    return lines


def _render_host(reservation: Reservation) -> list[str]:
    lines = [f"host {reservation.name} {{"]
    indent = "    "
    if reservation.mac:
        lines.append(f"{indent}hardware ethernet {reservation.mac};")
    if reservation.ip:
        lines.append(f"{indent}fixed-address {reservation.ip};")
    lines.extend(_render_options(reservation.options, indent))
    lines.extend(_render_extras(reservation.extras, indent))
    lines.append("}")
    return lines


def render_config(config: DhcpConfig) -> str:
    lines: list[str] = []
    for comment in config.comments:
        lines.extend(comment.splitlines() or [comment])
    if lines:
        lines.append("")

    top: list[str] = []
    if config.authoritative:
        top.append("authoritative;")
    top.extend(_render_options(config.server_options, ""))
    if config.next_server:
        top.append(f"next-server {config.next_server};")
    if config.boot_file:
        top.append(f"filename {_quote(config.boot_file)};")
    top.extend(_render_extras(config.extras, ""))
    lines.extend(top)

    blocks: list[list[str]] = []
    blocks.extend(_render_subnet(subnet) for subnet in config.subnets)
    blocks.extend(_render_host(reservation) for reservation in config.reservations)
    for block in blocks:
        if lines:
            lines.append("")
        lines.extend(block)
    return "\n".join(lines).rstrip() + "\n"

