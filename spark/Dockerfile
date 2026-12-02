# Image Spark du projet : l'image officielle + les dépendances Python du job temps réel + le dossier des checkpoints.
FROM apache/spark:3.5.9-scala2.12-java17-python3-r-ubuntu

USER root
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
 && mkdir -p /opt/spark-checkpoints && chown spark:spark /opt/spark-checkpoints

# Download Delta Lake and AWS S3 JARs for batch jobs
RUN mkdir -p /opt/spark/jars/delta && \
    curl -sL https://repo1.maven.org/maven2/io/delta/delta-spark_2.12/3.3.0/delta-spark_2.12-3.3.0.jar -o /opt/spark/jars/delta/delta-spark_2.12-3.3.0.jar && \
    curl -sL https://repo1.maven.org/maven2/io/delta/delta-storage/3.3.0/delta-storage-3.3.0.jar -o /opt/spark/jars/delta/delta-storage-3.3.0.jar && \
    curl -sL https://repo1.maven.org/maven2/org/apache/hadoop/hadoop-aws/3.3.4/hadoop-aws-3.3.4.jar -o /opt/spark/jars/delta/hadoop-aws-3.3.4.jar && \
    curl -sL https://repo1.maven.org/maven2/com/amazonaws/aws-java-sdk-bundle/1.12.262/aws-java-sdk-bundle-1.12.262.jar -o /opt/spark/jars/delta/aws-java-sdk-bundle-1.12.262.jar

USER spark