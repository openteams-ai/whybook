# Write data frames of the kernel to files that a notebook of another kernel reads.
#
# The R version of write_frames.py (design iteration 1.69): an agent that
# answers in a second notebook has the analyst's kernel write the frames that
# the cells to port read, into a folder beside the notebooks. Parquet needs
# the arrow package here, and a reader there; CSV needs neither.
# `args$format` is "parquet" when the other kernel reads parquet; without
# arrow here, a frame goes as CSV. It needs jsonlite and IRdisplay, which R
# kernels depend on. The program refuses a name that holds / or \, a folder
# or a file that is a symbolic link, and a file outside the kernel's folder:
# the notebook's folder can come from someone else.
.whybook_write_frames <- function(args) {
  folder <- if (is.null(args$folder)) "from_r" else as.character(args$folder)
  wanted <- if (identical(args$format, "parquet")) "parquet" else "csv"
  files <- list()
  errors <- list()
  root <- normalizePath(getwd(), winslash = "/")
  # Why the program does not write at a path, or NULL. The path's folder
  # must exist: a file's real path is its folder's, with its own name.
  refusal <- function(path) {
    # Sys.readlink gives NA for a path that does not exist.
    link <- Sys.readlink(path)
    if (!is.na(link) && nzchar(link)) {
      return(paste(path, "is a symbolic link"))
    }
    real <- file.path(normalizePath(dirname(path), winslash = "/", mustWork = FALSE), basename(path))
    if (real != root && !startsWith(real, paste0(root, "/"))) {
      return(paste(path, "is outside the kernel's folder"))
    }
    NULL
  }
  for (name in as.character(unlist(args$frames))) {
    if (grepl("[/\\\\]", name)) {
      errors[[length(errors) + 1]] <- list(frame = name, error = paste0(name, " is not a name for a file: it holds a / or a \\"))
      next
    }
    if (!exists(name, envir = globalenv(), inherits = FALSE)) {
      errors[[length(errors) + 1]] <- list(frame = name, error = paste("no variable named", name))
      next
    }
    value <- get(name, envir = globalenv())
    if (!is.data.frame(value)) {
      errors[[length(errors) + 1]] <- list(frame = name, error = paste(name, "is not a data frame"))
      next
    }
    format <- if (wanted == "parquet" && requireNamespace("arrow", quietly = TRUE)) "parquet" else "csv"
    path <- file.path(folder, paste0(name, ".", format))
    refused <- refusal(folder)
    if (!is.null(refused)) {
      errors[[length(errors) + 1]] <- list(frame = name, error = refused)
      next
    }
    existed <- file.exists(path)
    written <- tryCatch(
      {
        dir.create(folder, showWarnings = FALSE, recursive = TRUE)
        refused <- refusal(path)
        if (!is.null(refused)) {
          stop(refused)
        }
        if (format == "parquet") {
          arrow::write_parquet(value, path)
        } else {
          utils::write.csv(value, path, row.names = FALSE)
        }
        TRUE
      },
      error = function(e) {
        errors[[length(errors) + 1]] <<- list(frame = name, error = conditionMessage(e))
        FALSE
      }
    )
    if (!written) {
      next
    }
    columns <- lapply(utils::head(names(value), 200), function(column) {
      list(name = column, type = class(value[[column]])[1])
    })
    files[[length(files) + 1]] <- list(
      frame = name,
      path = path,
      format = format,
      rows = nrow(value),
      columns = columns,
      existed = existed
    )
  }
  IRdisplay::publish_mimebundle(list(
    "application/vnd.whybook.result+json" = list(folder = folder, files = files, errors = errors)
  ))
}
