# Count the rows that go into and come out of each step of a cell, while the cell runs.
#
# The R version of row_counts.py, which has the five kinds of a change. A step
# is a call at the top level of a cell, such as `merge(samples, diet)` or each
# part of a pipe, `samples |> left_join(diet) |> filter(age > 40)`. No function
# of a library is named here: the tables are read as data frames.
#
# The code of the cell runs as it is written, because many functions of R read
# the code of their arguments, and a warning or a traceback prints it. While
# the cell runs, an environment before the packages holds a watched copy of
# each function that the cell calls, as base::trace makes one: the function
# with an on.exit() that gives the recorder the call and its value. A function
# that is not a plain closure of a package, such as one of the notebook, has no
# copy. Its step is read from the names in the code when the cell assigns it,
# `m <- clean(a, b)`, and so is an index, `old <- visits[visits$age > 90, ]`.
# An index states its condition, so it is kept only when no row is left.
#
# xeus-r and IRkernel run a cell with evaluate::evaluate(), whose
# parse_all.character() gives the expressions of the code. The recorder stands
# in for that function, and adds a call of its own before each expression that
# has steps. A silent request, as the view's own programs are, and a document
# that knitr runs in a cell are no cells.
#
# The environment of the function that stands in holds `kept`: the code of the
# cells, and the steps of each cell's last run, which analyze_cells.R reads.
# They hold counts, and no value of a table. `{"uninstall": true}` puts the
# function of evaluate back.
#
# The frontend bundle holds the text of this file (scripts/embed-kernel-code.mjs)
# and runs it as it runs analyze_cells.R.
.whybook_row_counts <- function(args) {
  # Without the names of the notebook, where `c` or `unique` may be something else, and without the watched copies.
  if (!identical(environment(sys.function()), baseenv())) {
    clean <- sys.function()
    environment(clean) <- baseenv()
    return(clean(args))
  }
  version <- 1L
  max_passes <- 20L # Passes of a loop whose steps are looked at.
  max_compared <- 5L # Passes whose rows are compared: a comparison takes longer than a small join.
  max_calls <- 1000L # Calls of one function before its copy goes, so that a tight loop runs at its own speed.
  max_seconds <- 1 # Time for the comparisons of one run of a cell.
  max_rows <- 5e6 # Rows of two tables that are compared.
  exact_rows <- 50000L # Rows of two tables that are compared in full, and not by a sample.
  sample_rows <- 5000L # Rows of a larger table that are followed.
  max_columns <- 200L # Columns among which the key of the rows is looked for.
  max_steps <- 20L # Steps kept for one cell.
  max_cells <- 1000L # Cells whose steps are kept.
  max_code <- 200000L # Characters of a cell that is read.
  # library() leaves an environment of this name out of its message about the objects that a package hides.
  place <- "CheckExEnv"
  parser <- "parse_all.character"

  report <- function(on) {
    IRdisplay::publish_mimebundle(list("application/vnd.whybook.result+json" = list(version = version, on = on)))
  }
  if (!requireNamespace("evaluate", quietly = TRUE) || !is.function(asNamespace("evaluate")[[parser]])) {
    return(report(FALSE))
  }
  evaluate <- asNamespace("evaluate")
  put <- function(fn) {
    unlockBinding(parser, evaluate)
    on.exit(lockBinding(parser, evaluate))
    assign(parser, fn, envir = evaluate)
  }
  before <- get0("kept", envir = environment(evaluate[[parser]]), inherits = FALSE)
  if (!is.null(before) && (isTRUE(args$uninstall) || before$version != version)) {
    put(before$original)
    before <- NULL
  }
  if (isTRUE(args$uninstall) || !is.null(before)) {
    return(report(!is.null(before)))
  }
  original <- evaluate[[parser]]
  kept <- new.env()
  kept$version <- version
  kept$original <- original
  kept$codes <- character()
  kept$steps <- list()
  kept$error <- NULL
  # What is known of the cell that runs, or NULL.
  run <- NULL

  failed <- function(error) assign("error", conditionMessage(error), envir = kept)

  # The steps of the code, from R's own tokens, an inner step before the one that takes its value.
  #
  # An argument of a step is the name of a variable, the number of the step that
  # gives it, "" where it cannot be a table, or NA where it is not known.
  steps_of <- function(code) {
    # A kernel gives its code without an encoding, and R then counts the bytes of a line for its columns.
    d <- utils::getParseData(parse(text = enc2utf8(code), keep.source = TRUE), includeText = NA)
    if (is.null(d) || !nrow(d)) {
      return(list())
    }
    d <- d[d$token != "COMMENT", ]
    token <- d$token
    children <- split(seq_len(nrow(d)), d$parent)
    kids <- function(row) children[[as.character(d$id[row])]]
    code_of <- function(row) str2lang(if (d$terminal[row]) d$text[row] else utils::getParseText(d, d$id[row]))
    is_code <- function(rows) token[rows] %in% c("expr", "expr_or_assign_or_help", "equal_assign", "forcond")
    # The token of a variable or a constant: x for the expr of x.
    only <- function(row) {
      while (!d$terminal[row] && length(found <- kids(row)) == 1L) row <- found
      row
    }
    pipes <- c("|>", "%>%", "%<>%", "%T>%")
    is_pipe <- function(row) length(found <- kids(row)) == 3L && d$text[found[2]] %in% pipes
    is_call <- function(row) length(found <- kids(row)) >= 3L && token[found[2]] == "'('" && token[found[1]] == "expr"
    steps <- list()
    statement <- 0L
    loops <- 0L

    # The function that a call names, `left_join` or `dplyr::left_join`, and its place; NULL for any other, such as fit$predict.
    named <- function(row) {
      parts <- if (d$terminal[row]) row else kids(row)
      last <- parts[length(parts)]
      if (!token[last] %in% c("SYMBOL", "SYMBOL_FUNCTION_CALL") || !length(parts) %in% c(1L, 3L)) {
        return(NULL)
      }
      if (length(parts) == 3L && token[parts[2]] != "NS_GET") {
        return(NULL)
      }
      name <- as.character(str2lang(d$text[last]))
      list(name = name, package = if (length(parts) == 3L) d$text[parts[1]] else "", at = c(d$line1[last], d$col1[last]))
    }
    add <- function(...) {
      steps[[length(steps) + 1L]] <<- list(..., statement = statement, loop = loops > 0L, shown = FALSE)
      length(steps)
    }
    arguments <- function(row) {
      found <- kids(row)[-1]
      found[token[found] == "expr"]
    }

    # A call that gets the value on the left of a pipe where `slot` is, or first where no argument is.
    piped <- function(left, right, call, slot) {
      right <- if (is_call(right)) right else only(right)
      callee <- named(if (is_call(right)) kids(right)[1] else right)
      if (is.null(callee)) {
        return(NA)
      }
      rows <- if (is_call(right)) arguments(right) else integer()
      taken <- lapply(rows, function(row) if (d$text[only(row)] == slot) left else value(row))
      if (!any(d$text[vapply(rows, only, 1L)] == slot)) taken <- c(list(left), taken)
      add(name = callee$name, package = callee$package, at = callee$at, code = callee$name, call = call, args = taken)
    }

    # Finds the steps of an expression, and gives it as an argument of the step around it.
    value <- function(row) {
      one <- only(row)
      if (d$terminal[one]) {
        return(if (token[one] == "SYMBOL") as.character(str2lang(d$text[one])) else "")
      }
      row <- one
      found <- kids(row)
      if (token[found[1]] %in% c("FUNCTION", "'\\\\'") || any(token[found] == "'~'")) {
        return("")
      }
      if (is_pipe(row)) {
        left <- value(found[1])
        if (d$text[found[2]] == "|>") {
          return(piped(left, found[3], code_of(row), "_"))
        }
        # magrittr calls f(b) as f(., b), and f as f(.).
        call <- code_of(found[3])
        if (!is_call(found[3])) call <- as.call(list(call))
        if (!any(vapply(as.list(call)[-1], identical, NA, quote(.)))) {
          call <- as.call(append(as.list(call), list(quote(.)), 1L))
        }
        step <- piped(left, found[3], call, ".")
        return(if (d$text[found[2]] == "%T>%") left else step)
      }
      if (is_call(row)) {
        callee <- named(found[1])
        taken <- lapply(arguments(row), value)
        if (is.null(callee)) {
          return(NA)
        }
        return(add(name = callee$name, package = callee$package, at = callee$at, code = callee$name, call = code_of(row), args = taken))
      }
      if (token[found[1]] == "expr" && length(found) > 1L && token[found[2]] %in% c("'['", "LBB", "'$'", "'@'")) {
        owner <- value(found[1])
        if (token[found[2]] != "'['") {
          return(NA)
        }
        # In data.table's x[i], the rows of the result are those of i.
        inside <- if (token[found[3]] == "expr") only(found[3]) else NA
        by <- if (!is.na(inside) && token[inside] == "SYMBOL") list(d$text[inside]) else list()
        text <- code_of(row)
        cut <- function(part, length) {
          part <- paste(trimws(deparse(part, width.cutoff = 500L)), collapse = " ")
          if (nchar(part) > length) paste0(substr(part, 1L, length - 1L), "\u2026") else part
        }
        inner <- sub("^x\\[(.*)\\]$", "\\1", cut(as.call(c(as.name("["), as.name("x"), as.list(text)[-(1:2)])), 1000L))
        return(add(
          name = NA_character_, package = "", at = c(d$line1[found[2]], d$col1[found[2]]),
          code = paste0(cut(text[[2]], 30L), "[", if (nchar(inner) > 40L) paste0(substr(inner, 1L, 39L), "\u2026") else inner, "]"),
          call = NULL, args = c(by, list(owner))
        ))
      }
      assigned <- which(token[found] %in% c("LEFT_ASSIGN", "EQ_ASSIGN", "RIGHT_ASSIGN"))
      if (length(assigned) == 1L) {
        return(value(found[if (token[found[assigned]] == "RIGHT_ASSIGN") 1L else 3L]))
      }
      # An operator of a package may read its code, as %dopar% does.
      if (!any(token[found] == "SPECIAL")) {
        looped <- any(token[found] %in% c("FOR", "WHILE", "REPEAT"))
        loops <<- loops + looped
        for (part in found[is_code(found)]) if (token[part] == "forcond") value(kids(part)[4]) else value(part)
        loops <<- loops - looped
      }
      NA
    }

    # A value that is shown or thrown away is no step, and the steps that it takes its value from are.
    shown <- function(row, top = FALSE) {
      found <- if (d$terminal[row]) integer() else kids(row)
      controls <- c("'{'", "'('", "IF", "FOR", "WHILE", "REPEAT")
      assigned <- any(token[found] %in% c("LEFT_ASSIGN", "EQ_ASSIGN", "RIGHT_ASSIGN")) || (is_pipe(row) && d$text[found[2]] == "%<>%")
      if (length(found) && token[found[1]] %in% controls && !assigned) {
        looped <- token[found[1]] %in% c("FOR", "WHILE", "REPEAT")
        loops <<- loops + looped
        for (part in found[is_code(found)]) if (token[part] == "forcond") value(kids(part)[4]) else shown(part)
        loops <<- loops - looped
        return()
      }
      step <- value(row)
      if (is.integer(step)) steps[[step]]$shown <<- !assigned
      if (top && assigned && is.integer(step) && length(found) == 3L) {
        target <- only(found[if (token[found[2]] == "RIGHT_ASSIGN") 3L else 1L])
        if (token[target] == "SYMBOL") steps[[step]]$target <<- as.character(str2lang(d$text[target]))
      }
    }
    tops <- which(d$parent == 0L & is_code(seq_len(nrow(d))))
    for (statement in seq_along(tops)) shown(tops[statement], top = TRUE)
    list(steps = steps, statements = length(tops))
  }

  # The table of a name where a step reads it.
  look_up <- function(name, from) {
    if (exists(name, envir = globalenv(), inherits = FALSE) && bindingIsActive(name, globalenv())) {
      return(NULL)
    }
    get0(name, envir = from)
  }

  # Whether a step may take a table, before its statement runs: a name that is not there yet may become one.
  may_take_table <- function(step) {
    for (arg in step$args) {
      if (!is.character(arg)) return(TRUE)
      if (nzchar(arg) && (!exists(arg, envir = globalenv()) || is.data.frame(look_up(arg, globalenv())))) return(TRUE)
    }
    FALSE
  }

  # Whether a step whose value is not known takes a table, such as diet[diet$week > 1, ].
  takes_table <- function(step, read) {
    any(vapply(step$args, function(arg) {
      if (is.na(arg)) FALSE else if (is.integer(arg)) takes_table(run$steps[[arg]], read) else nzchar(arg) && is.data.frame(read(arg))
    }, NA))
  }

  # Whether `::` finds a function, or may find it once the package is loaded.
  can_find <- function(package, name) {
    if (isNamespaceLoaded(package)) name %in% getNamespaceExports(package) else nzchar(system.file(package = package))
  }

  # The numbers of the rows of some columns: equal rows have one number.
  numbered <- function(columns) {
    numbers <- NULL
    for (column in columns) {
      part <- match(column, unique(column))
      if (!is.null(numbers)) {
        both <- numbers * (max(part, 0L) + 1) + part
        part <- match(both, unique(both))
      }
      numbers <- part
    }
    numbers
  }

  # The columns of both tables that hold the same kind of values. A join may
  # match whole numbers with decimals, and a factor with text.
  shared <- function(before, after) {
    kind <- function(column) {
      if (is.factor(column)) "character" else if (is.object(column)) class(column) else if (is.numeric(column)) "number" else class(column)
    }
    names <- intersect(names(before), names(after))
    names[vapply(names, function(name) identical(kind(.subset2(before, name)), kind(.subset2(after, name))), NA)]
  }

  # What became of the rows of `before`, and whether each row of `after` is one of them (`same`).
  #
  # It counts the rows that were followed, are gone and are repeated, and the
  # fewest and most copies. A summary by group keeps one column of the table,
  # which does not tell its rows apart, so its rows are other rows.
  fate <- function(before, after) {
    plain <- function(column) if (is.factor(column)) as.character(column) else as.vector(unclass(column))
    alike <- shared(before, after)
    simple <- function(name) {
      column <- .subset2(before, name)
      is.atomic(column) && is.null(dim(column)) && is.null(dim(.subset2(after, name)))
    }
    names <- utils::head(Filter(simple, alike), max_columns)
    rows <- nrow(before)
    if (!length(names) || !rows) {
      return(NULL)
    }
    few <- seq_len(min(rows, sample_rows))
    head <- lapply(names, function(name) plain(.subset2(before, name)[few]))
    # The columns with the most values, until they tell the rows apart.
    most_first <- order(-vapply(head, function(column) length(unique(column)), 1L))
    numbers <- NULL
    told <- integer()
    for (at in most_first) {
      numbers <- numbered(c(if (!is.null(numbers)) list(numbers), head[at]))
      told <- c(told, max(numbers))
      if (max(numbers) == length(few)) break
    }
    key <- names[most_first[seq_len(min(which.max(told), 8L))]]
    apart <- max(told) == length(few) || length(alike) == length(before)
    old <- lapply(key, function(name) plain(.subset2(before, name)))
    new <- lapply(key, function(name) plain(.subset2(after, name)))
    # How often each different row is in both tables, or each row that equals a picked one.
    tally <- function(picked = NULL) {
      near <- function(columns) {
        if (is.null(picked)) return(columns)
        keep <- Reduce(`&`, Map(`%in%`, columns, picked))
        lapply(columns, `[`, keep)
      }
      was <- near(old)
      now <- near(new)
      numbers <- numbered(if (is.null(picked)) Map(c, was, now) else Map(c, picked, was, now))
      size <- max(numbers, 0L)
      first <- if (is.null(picked)) 0L else length(picked[[1]])
      wanted <- if (first) tabulate(numbers[seq_len(first)], size) > 0L else TRUE
      last <- first + length(was[[1]])
      list(
        was = tabulate(numbers[first + seq_along(was[[1]])], size) * wanted,
        now = tabulate(numbers[last + seq_along(now[[1]])], size) * wanted
      )
    }
    # Steps of the golden ratio spread the picks evenly with no period, and leave the random numbers of the notebook alone.
    pick <- function(columns) {
      size <- length(columns[[1]])
      at <- unique(floor(size * ((seq_len(sample_rows) * 0.6180339887498949) %% 1)) + 1)
      lapply(columns, `[`, at)
    }
    large <- rows + nrow(after) > exact_rows && rows > sample_rows
    counted <- if (large) tally(pick(old)) else tally()
    followed <- sum(counted$was)
    gone <- sum(pmax(counted$was - counted$now, 0L))
    if (large && gone == followed) {
      # None of the picked rows is left. The step may have kept a few of many, so follow the rows that it gave.
      counted <- tally(pick(new))
      followed <- rows
      gone <- rows - sum(pmin(counted$was, counted$now))
    }
    if (gone == followed) {
      # No row is as it was: the step changed the values.
      return(NULL)
    }
    was <- counted$was
    now <- counted$now
    several <- was > 0L & now > was
    times <- now[several] %/% was[several]
    counts <- list(followed = followed, gone = gone, repeated = sum(was[several]))
    if (length(times)) counts <- c(counts, list(fewest = min(times), most = max(times)))
    list(counts = counts, same = apart && !any(now[was == 0L] > 0L))
  }

  # The columns that a join adds to the first table, and the rows without a value in any of them.
  unmatched <- function(first, others, unknown, after) {
    # A column of both tables comes back under other names, such as k.x and k.y.
    added <- setdiff(names(after), names(first))
    if (!unknown) added <- intersect(added, unlist(lapply(others, names)))
    empty <- length(added) > 0L
    for (name in added) {
      column <- .subset2(after, name)
      missing <- if (is.list(column)) vapply(column, is.null, NA) else if (is.null(dim(column))) is.na(column) else FALSE
      empty <- empty & missing
      if (!any(empty)) break
    }
    list(added = length(added), empty = sum(empty))
  }

  # What a step did to the rows of its first table, or NULL. `unknown` says that it took a value that is not known.
  change_of <- function(tables, unknown, index, after, compared) {
    sizes <- vapply(tables, nrow, 1L)
    rows <- sizes[1]
    out <- nrow(after)
    alone <- length(tables) < 2L && !unknown
    # Tables put one below the other keep every row once.
    if (out == sum(sizes) && !unknown || (out == rows && alone)) {
      return(NULL)
    }
    if (!out) {
      return(list(kind = "none", rows = rows, out = out))
    }
    fewer <- out < rows
    whole <- function(table) length(table) > 0L && !anyDuplicated(names(table))
    if (!compared || (fewer && index && alone) || rows + out > max_rows || !whole(tables[[1]]) || !whole(after)) {
      return(NULL)
    }
    fared <- fate(tables[[1]], after)
    joined <- any(vapply(tables[-1], function(table) length(shared(table, after)) > 0L, NA)) ||
      (unknown && isTRUE(fared$same) && length(setdiff(names(after), names(tables[[1]]))) > 0L)
    # A summary of one table gives rows that the table does not have.
    if (is.null(fared) || !(joined || fared$same) || (!joined && (out == rows || (fewer && index)))) {
      return(NULL)
    }
    counts <- fared$counts
    if (fewer) {
      if (!counts$repeated && !(joined && counts$gone)) {
        # Each row of the result is one row of the table, so no sample is needed to count the others.
        counts$followed <- rows
        counts$gone <- rows - out
      }
      return(c(list(kind = if (joined) "lost" else "fewer", rows = rows, out = out), counts))
    }
    if (out == rows && !counts$repeated) {
      blank <- unmatched(tables[[1]], tables[-1], unknown, after)
      return(if (blank$empty) c(list(kind = "unmatched", rows = rows, out = out), counts, blank))
    }
    # A step that repeats every row as often, such as a change to the long form, tells nothing of the rows.
    if (counts$repeated && (counts$repeated < counts$followed || counts$fewest != counts$most)) {
      return(c(list(kind = "repeated", rows = rows, out = out), counts))
    }
    NULL
  }

  # A step gave a value. `read` finds the table of a name, and `first` is the first argument where it is known.
  gave <- function(at, value, read, first = NULL) {
    step <- run$steps[[at]]
    entry <- as.character(at)
    pass <- run$passes[at] <- run$passes[at] + 1L
    is_table <- is.data.frame(value)
    if (at %in% run$fed) run$given[[entry]] <- if (is_table) value else FALSE
    known <- run$found[[entry]]
    # After a pass of a loop with fewer rows, one with none counts more.
    open <- is.null(known) || (known$kind == "fewer" && is_table && !nrow(value))
    if (!is_table || step$shown || !open || pass > max_passes || run$spent >= max_seconds) {
      return()
    }
    begun <- proc.time()[[3]]
    on.exit(run$spent <- run$spent + proc.time()[[3]] - begun)
    tables <- list()
    frame <- NULL
    unknown <- FALSE
    at_first <- TRUE
    for (arg in step$args) {
      table <- if (is.na(arg)) NULL else if (is.integer(arg)) run$given[[as.character(arg)]] else if (nzchar(arg)) read(arg) else FALSE
      if (is.null(table) && at_first) table <- first
      if (is.data.frame(table)) {
        if (!length(tables) && is.character(arg)) frame <- arg
        tables <- c(tables, list(table))
      } else if (is.null(table) && !is.character(arg)) {
        if (!length(tables)) {
          return()
        }
        unknown <- unknown || (is.integer(arg) && takes_table(run$steps[[arg]], read))
      }
      at_first <- FALSE
    }
    if (length(tables)) {
      found <- change_of(tables, unknown, is.na(step$name), value, pass <= max_compared)
      if (!is.null(found)) run$found[[entry]] <- c(if (!is.null(frame)) list(frame = frame), found, if (step$loop) list(pass = pass))
    }
  }

  # The function with an on.exit() that gives the recorder its value. A generic
  # has evaluated its first argument to choose the method, and no other
  # argument is sure to be.
  watched <- function(key, fn) {
    generic <- "UseMethod" %in% all.names(body(fn)) && any(grepl("UseMethod\\(\"[^\"]+\"\\)", deparse(body(fn))))
    first <- if (generic) names(formals(fn))[1] else ""
    returns <- as.call(list(returned, key, setdiff(first, "...")[1], quote(environment()), quote(returnValue())))
    body(fn) <- call("{", call("on.exit", returns), body(fn))
    fn
  }
  can_watch <- function(fn) typeof(fn) == "closure" && !is.object(fn) && !isS4(fn)
  key_of <- function(step) if (nzchar(step$package)) paste0(step$package, "::", step$name) else step$name

  # Whether a function was called by the code of the cell: magrittr calls it from an environment that holds `.` alone.
  from_cell <- function(caller) {
    while (!identical(caller, globalenv()) && identical(ls(caller, all.names = TRUE), ".")) caller <- parent.env(caller)
    identical(caller, globalenv())
  }

  # A watched function returns `value`.
  returned <- function(key, first, frame, value) {
    call <- sys.call(sys.parent())
    caller <- parent.frame(2L)
    if (is.null(run)) {
      return(invisible())
    }
    tryCatch(suppressWarnings({
      calls <- run$calls[key] <- sum(run$calls[key], 1L, na.rm = TRUE)
      if (calls == max_calls) {
        run$wanted <- setdiff(run$wanted, key)
        if (place %in% search()) rm(list = intersect(key, ls(place, all.names = TRUE)), envir = as.environment(place))
      }
      mine <- Filter(function(at) key_of(run$steps[[at]]) == key && identical(run$steps[[at]]$call, call), run$now)
      if (length(mine) && from_cell(caller)) {
        # Two steps with the same code run in their order.
        at <- mine[which.min(run$passes[mine])]
        gave(at, value, function(name) look_up(name, caller), if (!is.na(first) && nzchar(first) && is.data.frame(value)) get0(first, envir = frame, inherits = FALSE))
      }
    }), error = failed)
    invisible()
  }

  # Stands for `::` where the cell calls a function by its package.
  from_package <- function(pkg, name) {
    package <- as.character(substitute(pkg))
    name <- as.character(substitute(name))
    fn <- eval(call("::", as.name(package), as.name(name)))
    key <- paste0(package, "::", name)
    if (is.null(run) || !key %in% run$wanted || !can_watch(fn)) {
      return(fn)
    }
    if (is.null(run$copies[[key]])) run$copies[[key]] <- watched(key, fn)
    run$copies[[key]]
  }

  unwatch <- function() {
    if (place %in% search()) detach(place, character.only = TRUE)
    run$now <- integer()
    run$wanted <- character()
    run$copies <- run$given <- run$held <- list()
  }

  # Before a statement of the cell: put a copy of each function that it calls before the packages.
  watch <- function(number) {
    unwatch()
    copies <- list()
    for (at in which(vapply(run$steps, function(step) step$statement == number, NA))) {
      step <- run$steps[[at]]
      if (!is.null(step$target)) {
        names <- unlist(Filter(function(arg) is.character(arg) && nzchar(arg), step$args))
        run$held <- lapply(stats::setNames(nm = names), look_up, from = globalenv())
      }
      if (is.na(step$name)) next
      run$now <- c(run$now, at)
      if (step$shown || !may_take_table(step)) next
      if (nzchar(step$package)) {
        if (can_find(step$package, step$name)) run$wanted <- c(run$wanted, key_of(step))
      } else if (is.null(copies[[step$name]]) && !exists(step$name, envir = globalenv(), mode = "function", inherits = FALSE)) {
        fn <- get0(step$name, envir = parent.env(globalenv()), mode = "function")
        if (!is.null(fn) && can_watch(fn)) copies[[step$name]] <- watched(step$name, fn)
      }
    }
    if (length(run$wanted)) copies[["::"]] <- from_package
    # attach() gives a message where a copy hides a function of a package.
    if (length(copies)) attach(copies, name = place, pos = 2L, warn.conflicts = FALSE)
  }

  # After a statement that assigns the value of a step: read it from the variable where no copy saw it.
  read_target <- function(number) {
    for (at in which(vapply(run$steps, function(step) step$statement == number && !is.null(step$target), NA))) {
      if (!run$passes[at]) {
        gave(at, get0(run$steps[[at]]$target, envir = globalenv(), inherits = FALSE), function(name) run$held[[name]])
      }
    }
  }

  # A call that evaluate() runs between two statements. It leaves .Last.value as it is.
  between <- function(work) {
    function(number) {
      tryCatch(suppressWarnings(work(number)), error = failed)
      invisible(get0(".Last.value", envir = baseenv()))
    }
  }

  ended <- function() {
    tryCatch(
      {
        unwatch()
        found <- lapply(names(run$found), function(entry) {
          step <- run$steps[[as.integer(entry)]]
          c(list(at = step$at, code = step$code), run$found[[entry]])
        })
        late <- vapply(found, function(step) step$kind %in% c("fewer", "unmatched"), NA)
        found <- utils::head(found[order(late)], max_steps)
        old <- match(run$code, kept$codes)
        if (!is.na(old)) {
          kept$codes <- kept$codes[-old]
          kept$steps <- kept$steps[-old]
        }
        kept$codes <- utils::tail(c(kept$codes, run$code), max_cells)
        kept$steps <- utils::tail(c(kept$steps, list(found)), max_cells)
      },
      error = failed
    )
    run <<- NULL
  }

  # The expressions of a cell, with the calls of the recorder between them.
  started <- function(parsed, code, frame) {
    run <<- new.env()
    do.call("on.exit", list(as.call(list(ended)), TRUE), envir = frame)
    run$code <- code
    read <- if (nchar(code) <= max_code) steps_of(code)
    run$steps <- read$steps
    run$passes <- integer(length(run$steps))
    run$fed <- unlist(lapply(run$steps, function(step) Filter(is.integer, step$args)))
    run$calls <- integer()
    run$found <- list()
    run$spent <- 0
    if (!length(run$steps)) {
      return(parsed)
    }
    lines <- parsed$expr
    stopifnot(sum(lengths(lines)) == read$statements)
    with_steps <- vapply(run$steps, function(step) step$statement, 1L)
    with_target <- with_steps[vapply(run$steps, function(step) !is.null(step$target), NA)]
    number <- 0L
    for (line in seq_along(lines)) {
      changed <- list()
      for (statement in as.list(lines[[line]])) {
        number <- number + 1L
        changed <- c(
          changed,
          # Also before the statement after it, so that its copies are gone: library() lists what a package hides.
          if (number %in% c(with_steps, with_steps + 1L)) list(as.call(list(between(watch), number))),
          list(statement),
          if (number %in% with_target) list(as.call(list(between(read_target), number)))
        )
      }
      if (length(changed)) lines[[line]] <- as.expression(changed)
    }
    parsed$expr <- lines
    parsed
  }

  stand_in <- function(x, filename = NULL, allow_error = FALSE) {
    parsed <- original(x, filename = filename, allow_error = allow_error)
    number <- sys.parent()
    if (!is.null(run) || !number || !identical(sys.function(number), evaluate$evaluate)) {
      return(parsed)
    }
    code <- paste(x, collapse = "\n")
    around <- sys.parents()[number]
    silent <- around > 0L && isTRUE(get0("silent", envir = sys.frame(around), inherits = FALSE))
    # A silent request of the view, in a kernel that names it otherwise.
    if (silent || grepl(".whybook_", code, fixed = TRUE)) {
      return(parsed)
    }
    frame <- sys.frame(number)
    tryCatch(started(parsed, code, frame), error = function(error) {
      failed(error)
      parsed
    })
  }
  put(stand_in)
  report(TRUE)
}
