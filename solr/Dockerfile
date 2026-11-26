FROM solr:9.8

USER root

ADD https://repo1.maven.org/maven2/org/locationtech/jts/jts-core/1.19.0/jts-core-1.19.0.jar \
    /opt/solr/server/solr-webapp/webapp/WEB-INF/lib/

RUN chmod 644 /opt/solr/server/solr-webapp/webapp/WEB-INF/lib/jts-core-1.19.0.jar

USER solr