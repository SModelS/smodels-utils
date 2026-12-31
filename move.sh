#!/bin/sh

TAG="3.3.1"

git tag -d $TAG
git push origin :$TAG
git tag $TAG
git push origin $TAG
