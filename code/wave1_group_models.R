#!/usr/bin/env Rscript
# Opt-in Wave 1 models. Base R only. No model is fitted during handoff preparation.
args <- commandArgs(trailingOnly=TRUE)
families <- c("H1_experience","H1_vulnerability","H2_activation_maps","H2_VS_ROI","H3_VS_DMN_ROI","H4_nested_common")
if (length(args)<3L || !args[2] %in% families)
  stop("Usage: Rscript code/wave1_group_models.R HANDOFF FAMILY NEW_OUTPUT_DIR [--four-way-baseline] [--neural-interactions]; FAMILY: ",paste(families,collapse=", "))
root <- args[1]; family <- args[2]; output <- args[3]
flags<-args[-(1:3)]
if(any(!flags %in% c("--four-way-baseline","--neural-interactions"))) stop("Unknown model option")
if(family %in% c("H1_vulnerability","H4_nested_common") && !"--four-way-baseline" %in% flags)
  stop("Confirm the proposed A*X*C*E baseline before running: --four-way-baseline")
if("--neural-interactions" %in% flags && family!="H4_nested_common") stop("Neural interactions apply to H4")
if (file.exists(output)) stop("Output already exists; choose a new directory")
ancestor<-dirname(output)
while(!dir.exists(ancestor)) ancestor<-dirname(ancestor)
repo<-suppressWarnings(system2("git",c("-C",shQuote(normalizePath(ancestor)),"rev-parse","--show-toplevel"),stdout=TRUE,stderr=FALSE))
if(length(repo)>0 && is.null(attr(repo,"status"))){
  dest<-if(startsWith(output,"/")) output else file.path(getwd(),output)
  if(system2("git",c("-C",shQuote(repo[1]),"check-ignore","-q","--",shQuote(file.path(dest,"FS","ordered-subjects.tsv"))))!=0)
    stop("Participant-level results in Git must go into an ignored directory")
}
read <- function(name) read.delim(file.path(root,name),colClasses="character",na.strings=c("n/a",""),check.names=FALSE)
people <- read("participants.tsv"); member <- read("model_membership.tsv")
images <- read("activation_inputs.tsv")
if (anyDuplicated(people$participant_id) || anyNA(people$session_id) || any(people$session_id!="ses-01")) stop("Invalid baseline keys")
asnum <- function(x) {x <- as.numeric(x); if(!all(is.finite(x))) stop("Missing or nonfinite model input");x}
center <- function(x) {x <- asnum(x);x-mean(x)}
write_tab <- function(d,file) write.table(d,file,sep="\t",quote=FALSE,row.names=FALSE,na="n/a")
checked_fit <- function(form,data) {
  m <- lm(form,data=data,na.action=na.fail)
  if(m$rank<ncol(model.matrix(m)) || df.residual(m)<1L) stop("Rank deficient design or no residual df: ", deparse(form))
  m
}
write_vest <- function(mat,path,contrast=FALSE,names=NULL,group=FALSE) {
  con <- file(path,"wt");on.exit(close(con))
  if(contrast) for(i in seq_along(names)) writeLines(paste0("/ContrastName",i," ",names[i]),con)
  n <- ncol(mat)
  writeLines(c(paste("/NumWaves",n),paste(if(contrast) "/NumContrasts" else "/NumPoints",nrow(mat))),con)
  if(!group) writeLines(paste("/PPheights",paste(rep(1,if(contrast) nrow(mat) else n),collapse=" ")),con)
  if(contrast) writeLines(paste("/RequiredEffect",paste(rep(1,nrow(mat)),collapse=" ")),con)
  writeLines("/Matrix",con); write.table(mat,con,sep="\t",quote=FALSE,row.names=FALSE,col.names=FALSE)
}
plans <- list()
for (partner in c("FS","FC")) {
  m <- member[member$model==family & member$contrast==partner & member$eligible=="true",]
  if(!nrow(m)) stop("No eligible ",partner," rows for ",family,". Inspect model_membership.tsv; no fit or output.")
  if(anyDuplicated(m$participant_id) || any(!m$participant_id %in% people$participant_id)) stop("Invalid membership keys")
  d <- people[match(m$participant_id,people$participant_id),]; d$A<-center(d$age); d$E<-center(d$E);d$C<-center(d$C)
  getvar <- function(prefix) asnum(d[[paste0(prefix,"_",partner)]])
  if(family=="H2_activation_maps") {
    z <- images[images$contrast==partner,]
    if(anyDuplicated(z$participant_id) || !all(m$participant_id %in% z$participant_id)) stop("Image keys differ")
    z<-z[match(m$participant_id,z$participant_id),]
    if(any(z$live_check!="passed" | z$family!="phase_resolved_activation") || !identical(z$runs,d$retained_runs))
      stop("Wrong activation family, retained runs, or missing Linux2 image verification")
    X<-model.matrix(~A*E*C,d)
    if(qr(X)$rank<ncol(X) || nrow(X)<=ncol(X)) stop("Not enough independent cases for H2 design")
    plans[[partner]]<-list(d=d,z=z,X=X)
  } else {
    if(family %in% c("H1_vulnerability","H4_nested_common")) {
      d$Y<-asnum(d$FEVS);d$X<-center(getvar("X"));f<-Y~A*X*C*E
    } else { d$Y<-getvar(switch(family,H1_experience="X",H2_VS_ROI="V",H3_VS_DMN_ROI="K")); f<-Y~A*E*C }
    fits<-list(primary=checked_fit(f,d))
    if(family=="H4_nested_common"){
      d$V<-center(getvar("V"));d$K<-center(getvar("K"))
      fits<-list(behavior= fits$primary,with_neural=checked_fit(update(f,.~.+V+K),d))
      if("--neural-interactions" %in% flags)
        fits$with_neural_interactions<-checked_fit(update(f,.~.+A*E*V+A*E*K),d)
      stopifnot(all(vapply(fits,nobs,integer(1))==nrow(d)))
    }
    plans[[partner]]<-list(d=d,fits=fits)
  }
}
# Both contrasts passed membership and rank checks before writing anything.
if(!dir.create(output,recursive=TRUE,mode="0700")) stop("Cannot create output")
sources<-file.path(root,c("participants.tsv","model_membership.tsv","activation_inputs.tsv"))
write_tab(data.frame(path=normalizePath(sources),md5=unname(tools::md5sum(sources))),file.path(output,"input-checksums.tsv"))
writeLines(c(R.version.string,family,flags),file.path(output,"run.txt"))
for(partner in names(plans)){
  p<-plans[[partner]]; dest<-file.path(output,partner);dir.create(dest)
  write_tab(p$d[c("participant_id","session_id")],file.path(dest,"ordered-subjects.tsv"))
  if(family=="H2_activation_maps"){
    write_tab(p$z,file.path(dest,"ordered-images.tsv"));X<-p$X;write_tab(as.data.frame(X),file.path(dest,"design-columns.tsv"))
    write_vest(X,file.path(dest,"design.mat"));write_vest(matrix(1,nrow(X),1),file.path(dest,"design.grp"),group=TRUE)
    # Export both directions for each centered model term; not a multiple-testing plan.
    I<-diag(ncol(X)); write_vest(rbind(I,-I),file.path(dest,"design.con"),TRUE,
                                c(paste0("positive_",colnames(X)),paste0("negative_",colnames(X))))
  } else {
    writeLines(vapply(p$fits,function(m) paste(deparse(formula(m)),collapse=" "),character(1)),file.path(dest,"formulas.txt"))
    stats<-lapply(names(p$fits),function(n){
      model<-p$fits[[n]];tt<-coef(summary(model));ci<-confint(model)
      data.frame(model=n,term=rownames(tt),n=nobs(model),estimate=tt[,1],se=tt[,2],ci_low=ci[,1],ci_high=ci[,2],
                 p_uncorrected=tt[,4],adjusted_R2=summary(model)$adj.r.squared,row.names=NULL)
    });write_tab(do.call(rbind,stats),file.path(dest,"coefficients.tsv"))
    if(family=="H4_nested_common"){
      a<-do.call(stats::anova,unname(p$fits))
      write_tab(data.frame(model=names(p$fits),n=nrow(p$d),adjusted_R2=vapply(p$fits,function(x) summary(x)$adj.r.squared,numeric(1)),
                        increment_adjusted_R2=c(NA,diff(vapply(p$fits,function(x) summary(x)$adj.r.squared,numeric(1)))),
                        a,check.names=FALSE),file.path(dest,"nested-comparison.tsv"))
    }
  }
  message(family," ",partner,": ",nrow(p$d)," rows")
}
